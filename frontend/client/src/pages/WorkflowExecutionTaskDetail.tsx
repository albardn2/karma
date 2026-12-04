import { useState, useEffect, useRef } from "react";
import { useQuery, useMutation } from "@tanstack/react-query";
import { useRoute, Link, useLocation} from "wouter";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { Checkbox } from "@/components/ui/checkbox";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Form, FormControl, FormField, FormItem, FormLabel, FormMessage } from "@/components/ui/form";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import {
  ArrowLeft,
  CheckCircle,
  XCircle,
  Clock,
  AlertCircle,
  Loader2,
  Ban,
  Trash2,
  Pencil,
  SkipForward,
} from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { AppLayout } from "@/components/layout/AppLayout";
import { TaskExecutionProgress } from "@/components/TaskExecutionProgress";
import { TripOperatorMap } from "@/components/map/TripOperatorMap";
import { CustomerLocationMap } from "@/components/map/CustomerLocationMap";
import { CreateOrderDialog } from "@/components/customer-orders/CreateOrderDialog";
import { AddStopDialog } from "@/components/trips/AddStopDialog";
import { RemoveStopButton } from "@/components/trips/RemoveStopButton";
import { CreateRoutingStrategyDialog, type EditableStrategy } from "@/components/trips/CreateRoutingStrategyDialog";
import { StrategyPoolPreview } from "@/components/trips/StrategyPoolPreview";
import { CreateTripExpenseDialog } from "@/components/expenses/CreateTripExpenseDialog";
import { CustomerRecentOrders } from "@/components/customer-orders/CustomerRecentOrders";
import { TripStopVisitHistory } from "@/components/trips/TripStopVisitHistory";
import { apiErrorMessage, apiRequest, queryClient } from "@/lib/queryClient";
import { findSaleOption, hasRevenueOrderAtStop } from "@/lib/tripStopOutcome";
import { useToast } from "@/hooks/use-toast";
import type { WorkflowExecution } from "@/types/workflowExecution";
import type { TaskExecution, TaskExecutionPage, TaskExecutionComplete } from "@/types/taskExecution";
import type { Task } from "@shared/schema";
import type { TaskInputField, FieldType } from "@/types/taskInputs";

// dropdown row that opens the strategy builder instead of picking a value
const CREATE_STRATEGY_SENTINEL = "__create_strategy__";
// the one built-in strategy that routes nothing, so it needs no stop target
const MANUAL_STRATEGY = "manual";

export default function WorkflowExecutionTaskDetail() {
  const [, params] = useRoute("/workflow-execution/:workflow_uuid/:execution_uuid");
  const [, setLocation] = useLocation();
  const workflowUuid = params?.workflow_uuid || "";
  const executionUuid = params?.execution_uuid || "";
  const { toast } = useToast();
  const { user, isAdmin } = useAuth();
  // Show the builder entry only to users who can actually POST it. The
  // enforced backend gate for non-admins is the fine-grained endpoint ACL
  // (routing_strategy:create), which /auth/me exposes as
  // effective_permissions.endpoints (same source the Sidebar reads) — a role
  // check would hide the entry from an explicitly-granted user and show it to
  // an explicitly-revoked operation manager. Admins bypass the user ACL but
  // the tenant feature cap (account_permissions) binds them too.
  const grantsStrategy = (perms: any, action: string) =>
    Array.isArray(perms?.endpoints?.routing_strategy) &&
    perms.endpoints.routing_strategy.includes(action);
  const userPerms = (user as any)?.effective_permissions ?? null;
  const accountPerms = (user as any)?.account_permissions ?? null;
  // create and update are SEPARATE grants (permissions.METHOD_ACTIONS maps
  // POST->create, PUT->update), and the admin UI exposes them as independent
  // checkboxes — so "create + read" is a real configuration. Gating the edit
  // button on the create grant would show it to someone whose PUT 403s.
  const canActOnStrategy = (action: string) =>
    (isAdmin || (userPerms ? grantsStrategy(userPerms, action) : false)) &&
    (!accountPerms || grantsStrategy(accountPerms, action));
  const canCreateStrategy = canActOnStrategy('create');
  const canUpdateStrategy = canActOnStrategy('update');
  const { t, te, tef } = useLanguage();
  const [selectedTaskExecutionUuid, setSelectedTaskExecutionUuid] = useState<string | null>(null);
  const [showCancelDialog, setShowCancelDialog] = useState(false);
  const [showDeleteDialog, setShowDeleteDialog] = useState(false);
  const [showSkipFinishDialog, setShowSkipFinishDialog] = useState(false);
  const [strategyDialogOpen, setStrategyDialogOpen] = useState(false);
  const [editingStrategy, setEditingStrategy] = useState<EditableStrategy | null>(null);

  // Fetch workflow execution details (includes task_executions)
  const { data: workflowExecution, isLoading: executionLoading, error: executionError } = useQuery<WorkflowExecution>({
    queryKey: ["/workflow-execution/", executionUuid],
    queryFn: async () => {
      return await apiRequest(`/workflow-execution/${executionUuid}`);
    },
    enabled: !!executionUuid,
  });

  // a stop removed from the trip (POST .../remove-stop) is a skipped step that
  // nothing depends on any more: it is no step of the run, and the trip page
  // lists it as cancelled
  const taskExecutions = (workflowExecution?.task_executions || []).filter(
    (te) => !(te.operator === "trip_stop_operator" && te.status === "skipped"),
  );

  // Auto-select IN_PROGRESS task or first task
  useEffect(() => {
    if (taskExecutions.length > 0 && !selectedTaskExecutionUuid) {
      const inProgressTask = taskExecutions.find(te => te.status === "in_progress");
      setSelectedTaskExecutionUuid(inProgressTask?.uuid || taskExecutions[0].uuid);
    }
  }, [taskExecutions, selectedTaskExecutionUuid]);

  const selectedTaskExecution = taskExecutions.find(te => te.uuid === selectedTaskExecutionUuid);
  const finishTaskExecution = taskExecutions.find((te) => te.operator === "trip_finish_operator");

  // Fetch the task definition for the selected task execution
  const { data: task } = useQuery<Task>({
    queryKey: ["/task/", selectedTaskExecution?.task_uuid],
    queryFn: async () => {
      if (!selectedTaskExecution?.task_uuid) return null;
      const response = await apiRequest(`/task/${selectedTaskExecution.task_uuid}`);
      // Transform snake_case API response to camelCase for frontend
      if (response) {
        return {
          ...response,
          dependsOn: response.depends_on || response.dependsOn || null,
          callbackFns: response.callback_fns || response.callbackFns || null,
          taskInputs: response.task_inputs || response.taskInputs || null,
        };
      }
      return response;
    },
    enabled: !!selectedTaskExecution?.task_uuid,
  });

  // The strategy dropdown carries names only; editing one needs its uuid and
  // stored config. Fetched only when this form has a strategy field and the
  // user may write strategies, so read-only roles issue no request.
  const isStartTripTask = task?.operator === "start_trip_operator";
  const { data: savedStrategies } = useQuery<{ routing_strategies: EditableStrategy[] }>({
    queryKey: ["/routing-strategy/"],
    queryFn: () => apiRequest("/routing-strategy/?per_page=100"),
    enabled: !!isStartTripTask && (canCreateStrategy || canUpdateStrategy),
  });
  const strategyByName = new Map(
    (savedStrategies?.routing_strategies ?? []).map((row) => [row.name.toLowerCase(), row]),
  );

  // The 4th step IS the start, so the trip is under way exactly once that step
  // has completed. Used to decide whether the map shows a preview or the path.
  const tripStarted = taskExecutions.some(
    (te: any) => te.operator === "trip_operator" && te.status === "completed"
  );

  // Parse task inputs from the task definition
  const taskInputFields: TaskInputField[] = (() => {
    if (!task?.taskInputs) return [];
    
    try {
      // Handle if taskInputs is already parsed
      if (typeof task.taskInputs === 'object' && task.taskInputs !== null) {
        const taskInputsObj = task.taskInputs as any;
        // Check if it has fields property
        if ('fields' in taskInputsObj && Array.isArray(taskInputsObj.fields)) {
          return taskInputsObj.fields;
        }
        // Otherwise assume it's an array
        if (Array.isArray(task.taskInputs)) {
          return task.taskInputs;
        }
      }
      
      // If it's a string, parse it
      if (typeof task.taskInputs === 'string') {
        const parsed = JSON.parse(task.taskInputs);
        if (parsed.fields && Array.isArray(parsed.fields)) {
          return parsed.fields;
        }
        if (Array.isArray(parsed)) {
          return parsed;
        }
      }
      
      return [];
    } catch (e) {
      console.error('Error parsing task inputs:', e);
      return [];
    }
  })();

  // Create dynamic form schema based on task input fields
  const createFormSchema = () => {
    const schemaObject: Record<string, z.ZodTypeAny> = {};
    
    taskInputFields.forEach((field: TaskInputField) => {
      let fieldSchema: z.ZodTypeAny;
      
      switch (field.type) {
        case 'number': {
          let numberSchema: z.ZodTypeAny = z.coerce.number();
          if (field.min !== undefined && field.min !== null) {
            numberSchema = (numberSchema as z.ZodNumber).min(field.min);
          }
          if (field.max !== undefined && field.max !== null) {
            numberSchema = (numberSchema as z.ZodNumber).max(field.max);
          }
          // treat empty inputs as "not provided" instead of coercing "" to 0
          fieldSchema = z.preprocess(
            (v) => (v === "" || v === null || v === undefined ? undefined : v),
            field.required ? numberSchema : numberSchema.optional()
          );
          break;
        }
        case 'email':
          fieldSchema = z.string().email();
          break;
        case 'select':
          // A required select has to actually hold something. Marking one
          // `required` used to be decorative: the default value is '' and bare
          // z.string() accepts it, so the form submitted and the backend took it
          // (`outcome: str` accepts ""). The result is a stop whose outcome is
          // the empty string — falsy in both clients, so it renders as "no
          // outcome yet", never matches `ilike 'sale%'`, and drops silently out
          // of every sale count. Two rows in the local database are already in
          // that state. The outcome select is the only required select in the
          // system, so this bites exactly there.
          fieldSchema = field.required ? z.string().min(1) : z.string();
          break;
        case 'checklist':
          // same trap as the required select above: `required` on a checklist
          // was decorative — [] passed and the backend 400ed with a raw toast
          // instead of an inline error. Bites the setup form's assigned_date,
          // the system's first required checklist.
          fieldSchema = field.required
            ? z.array(z.string()).min(1)
            : z.array(z.string());
          break;
        case 'file_upload':
          fieldSchema = z.any(); // File uploads need special handling
          break;
        default:
          fieldSchema = z.string();
          if (field.min_length !== undefined && field.min_length !== null) {
            fieldSchema = (fieldSchema as z.ZodString).min(field.min_length);
          }
          if (field.max_length !== undefined && field.max_length !== null) {
            fieldSchema = (fieldSchema as z.ZodString).max(field.max_length);
          }
      }
      
      // Make field optional if not required
      if (!field.required) {
        fieldSchema = fieldSchema.optional();
      }
      
      schemaObject[field.name] = fieldSchema;
    });
    
    // Cross-field rule: a saved routing strategy has no total target without
    // desired_stops, and the backend refuses the submission (start_trip_operator).
    // Enforce it here so the dispatcher gets an inline field error instead of a
    // raw error toast after the round trip.
    const hasStrategy = taskInputFields.some((f: any) => f?.name === 'strategy');
    const hasDesiredStops = taskInputFields.some((f: any) => f?.name === 'desired_stops');
    if (hasStrategy && hasDesiredStops) {
      return z.object(schemaObject).superRefine((values: any, ctx) => {
        const strategy = String(values?.strategy ?? '').trim();
        if (!strategy || strategy.toLowerCase() === MANUAL_STRATEGY) return;
        const stops = values?.desired_stops;
        if (stops === undefined || stops === null || stops === '') {
          ctx.addIssue({
            code: z.ZodIssueCode.custom,
            path: ['desired_stops'],
            message: t('workflows.desiredStopsRequiredForStrategy'),
          });
        }
      });
    }
    return z.object(schemaObject);
  };

  const formSchema = createFormSchema();
  type FormData = z.infer<typeof formSchema>;

  // Create default values, checking for existing results
  const getDefaultValues = () => {
    const defaults: Record<string, any> = {};
    
    taskInputFields.forEach((field) => {
      // Check if we have existing results from the task execution
      if (selectedTaskExecution?.result && typeof selectedTaskExecution.result === 'object') {
        // Results are stored as label:value, so find the value by label
        const existingValue = selectedTaskExecution.result[field.label];
        if (existingValue !== undefined && existingValue !== null) {
          // stored results may not match the field shape (e.g. the backend
          // persists checklist manual_stops as a boolean) — coerce, or the
          // checklist renderer crashes calling .includes on a non-array
          if (field.type === 'checklist') {
            defaults[field.name] = Array.isArray(existingValue)
              ? existingValue
              : existingValue === true
                ? (field.options?.length ? [field.options[0]] : [])
                : typeof existingValue === 'string' && existingValue
                  ? [existingValue]
                  : [];
          } else {
            defaults[field.name] = existingValue;
          }
          return;
        }
      }
      
      // Default empty values
      defaults[field.name] = field.type === 'checklist' ? [] : '';
    });
    
    return defaults;
  };

  const form = useForm<FormData>({
    resolver: zodResolver(formSchema),
    defaultValues: getDefaultValues(),
  });

  // Reset form when selected task execution changes
  useEffect(() => {
    if (selectedTaskExecution && taskInputFields.length > 0) {
      form.reset(getDefaultValues());
    }
  }, [selectedTaskExecution?.uuid, taskInputFields.length]);

  // Keep the suggested trip name in step with the assignee and the regions.
  // Task execution completion mutation
  const completeTaskMutation = useMutation({
    mutationFn: async (data: FormData) => {
      if (!selectedTaskExecution) throw new Error(t('workflows.noTaskSelected'));
      
      // Convert form data to result object with label:value pairs
      const result: Record<string, any> = {};
      taskInputFields.forEach((field) => {
        result[field.label] = data[field.name];
      });

      const payload = {
        uuid: selectedTaskExecution.uuid,
        result,
      };

      return await apiRequest(`/task-execution/complete`, {
        method: "POST",
        body: payload,
      });
    },
    onSuccess: async () => {
      // Invalidate and refetch queries - wait for fresh data
      await queryClient.invalidateQueries({ queryKey: ["/task-execution/"] });
      await queryClient.refetchQueries({ queryKey: ["/workflow-execution/", executionUuid] });
      // completing a trip stop derives the customer's interest tag (and the
      // blacklist / prioritize flags) from the outcome, so every customer view
      // has to re-read — this is the web path that fires that rule
      queryClient.invalidateQueries({
        predicate: (query) => String(query.queryKey[0]).includes("/customer"),
      });
      
      // Find the next task in the DAG based on dependencies (using fresh data)
      const updatedExecution = queryClient.getQueryData<WorkflowExecution>(["/workflow-execution/", executionUuid]);
      if (updatedExecution?.task_executions) {
        const taskExecutions = updatedExecution.task_executions;
        const completedTaskName = selectedTaskExecution?.name;
        
        if (!completedTaskName) {
          toast({
            title: t('workflows.taskCompleted'),
            description: t('workflows.taskCompletedDesc'),
          });
          return;
        }
        
        // Find tasks that depend on the just-completed task
        const dependentTasks = taskExecutions.filter(te => {
          // Parse depends_on field (could be array of task names)
          const dependsOn = te.depends_on;
          if (!dependsOn) return false;
          
          // depends_on could be an array or a single value
          const dependencies = Array.isArray(dependsOn) ? dependsOn : [dependsOn];
          
          // Check if this task depends on the completed task
          return dependencies.includes(completedTaskName);
        });
        
        // Among dependent tasks, find all that are ready (all dependencies completed)
        const readyTasks = dependentTasks.filter(te => {
          const dependsOn = te.depends_on;
          const dependencies = Array.isArray(dependsOn) ? dependsOn : [dependsOn];
          
          // Check if all dependencies are completed
          const allDependenciesCompleted = dependencies.every(depName => {
            const depTask = taskExecutions.find(t => t.name === depName);
            return depTask?.status === "completed";
          });
          
          return allDependenciesCompleted && (te.status === "in_progress" || te.status === "not_started");
        });
        
        // Prioritize in_progress tasks over not_started
        const readyTask = readyTasks.find(te => te.status === "in_progress") || readyTasks.find(te => te.status === "not_started");
        
        if (readyTask) {
          // Auto-select the next task in the DAG
          setSelectedTaskExecutionUuid(readyTask.uuid);
          toast({
            title: t('workflows.taskCompleted'),
            description: t('workflows.loadingNextTask'),
          });
        } else {
          // No dependent tasks ready, check for any in_progress task
          const inProgressTask = taskExecutions.find(te => te.status === "in_progress");

          if (inProgressTask) {
            setSelectedTaskExecutionUuid(inProgressTask.uuid);
            toast({
              title: t('workflows.taskCompleted'),
              description: t('workflows.loadingNextTask'),
            });
          } else {
            // All tasks are complete or no next task available
            toast({
              title: t('workflows.taskCompleted'),
              description: t('workflows.allTasksCompleted'),
            });
          }
        }
      } else {
        toast({
          title: t('workflows.taskCompleted'),
          description: t('workflows.taskCompletedDesc'),
        });
      }
    },
    onError: (error: any) => {
      toast({
        title: t('common.error'),
        description: error.message || t('workflows.taskCompleteFailed'),
        variant: "destructive",
      });
    },
  });

  // Cancel workflow execution mutation
  const cancelExecutionMutation = useMutation({
    mutationFn: async () => {
      return await apiRequest(`/workflow-execution/cancel/${executionUuid}`, {
        method: "POST",
      });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["/workflow-execution/", executionUuid] });
      toast({
        title: t('workflows.executionCancelled'),
        description: t('workflows.executionCancelledDesc'),
      });
      setShowCancelDialog(false);
    },
    onError: (error: any) => {
      toast({
        title: t('common.error'),
        description: error.message || t('workflows.cancelFailed'),
        variant: "destructive",
      });
      setShowCancelDialog(false);
    },
  });

  // End the trip with stops still open: the server cancels every stop not
  // visited yet and finishes the trip in one write, so none is left open to
  // keep its customer out of later strategy-built trips.
  const skipAndFinishMutation = useMutation({
    mutationFn: async (): Promise<{ cancelled_stop_count: number }> => {
      return await apiRequest(`/workflow-execution/${executionUuid}/skip-and-finish`, {
        method: "POST",
        body: {},
      });
    },
    onSuccess: async (data) => {
      // the run, its trip and its stops all changed status: every list and
      // report showing them reads stale until refetched. Prefixes, because
      // some keys drop the trailing slash ("/workflow-execution" on the live
      // map) or extend it ("/trip-stop/customer-history", "/dashboard/my-trip-stops").
      await queryClient.invalidateQueries({
        predicate: (q) => {
          const key = String(q.queryKey[0] ?? "");
          return (
            key.startsWith("/workflow-execution") ||
            key.startsWith("/task-execution") ||
            key.startsWith("/trip") ||
            key.startsWith("/location/trip") ||
            (key.startsWith("/dashboard/") && key.includes("trip-stops"))
          );
        },
      });
      await queryClient.refetchQueries({ queryKey: ["/workflow-execution/", executionUuid] });
      if (finishTaskExecution) setSelectedTaskExecutionUuid(finishTaskExecution.uuid);
      const count = data?.cancelled_stop_count ?? 0;
      toast({
        title: t('workflows.tripSkippedAndFinished'),
        description:
          count === 0
            ? undefined
            : count === 1
              ? t('workflows.tripSkippedAndFinishedDescOne')
              : t('workflows.tripSkippedAndFinishedDesc', { count }),
      });
    },
    onError: (error: unknown) => {
      toast({
        title: t('common.error'),
        description: apiErrorMessage(error, t('workflows.skipAndFinishFailed')),
        variant: "destructive",
      });
    },
  });

  // Soft-delete workflow execution (admins only)
  const deleteExecutionMutation = useMutation({
    mutationFn: async () => {
      return await apiRequest(`/workflow-execution/${executionUuid}`, {
        method: "DELETE",
      });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["/workflow-execution/"] });
      queryClient.invalidateQueries({ queryKey: ["/trip/"] });
      toast({ title: t('workflows.executionDeleted') });
      setLocation(`/workflow-execution/${workflowUuid}`);
    },
    onError: (error: any) => {
      toast({
        title: t('workflows.executionDeleteFailed'),
        description: error.message,
        variant: "destructive",
      });
      setShowDeleteDialog(false);
    },
  });

  const handleTaskComplete = (data: FormData) => {
    completeTaskMutation.mutate(data);
  };

  const handleCancelExecution = () => {
    cancelExecutionMutation.mutate();
  };

  const getStatusIcon = (status: string) => {
    switch (status.toLowerCase()) {
      case "completed":
        return <CheckCircle className="h-4 w-4 text-green-500" />;
      case "failed":
        return <XCircle className="h-4 w-4 text-red-500" />;
      case "in_progress":
        return <Loader2 className="h-4 w-4 text-blue-500 animate-spin" />;
      case "not_started":
        return <Clock className="h-4 w-4 text-gray-400" />;
      default:
        return <AlertCircle className="h-4 w-4 text-yellow-500" />;
    }
  };

  const getStatusBadgeVariant = (status: string): "default" | "secondary" | "destructive" | "outline" => {
    switch (status.toLowerCase()) {
      case "completed":
        return "default";
      case "failed":
        return "destructive";
      case "in_progress":
        return "secondary";
      default:
        return "outline";
    }
  };

  const formatDate = (dateString: string | null | undefined) => {
    if (!dateString) return t('workflows.na');
    return new Date(dateString).toLocaleString("en-US", {
      year: "numeric",
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  };

  const calculateProgress = () => {
    if (taskExecutions.length === 0) return 0;
    // a stop cancelled by skip and finish is closed, so a finished run reads
    // 100% — but only a FINISHED one: a run ended by Cancel Execution cancels
    // every open step too, and must keep reading as the share actually done
    const runFinished = workflowExecution?.status === "completed";
    const completedCount = taskExecutions.filter(te =>
      te.status === "completed" || te.status === "failed" ||
      (runFinished && (te.status === "cancelled" || te.status === "skipped"))
    ).length;
    return (completedCount / taskExecutions.length) * 100;
  };

  // Route data for the TRIP step only. The planning steps (setup, route
  // calculation, trip creation) deliberately draw nothing: before the driver
  // is standing somewhere, any line on the map is a guess, and the map's
  // polyline falls back to straight hops between stops when no road geometry
  // exists — which reads as a planned route while being none. The trip step
  // draws the real path, refreshed by the re-sort against the driver's
  // position (POST /workflow-execution/<uuid>/resort-stops).
  const getTripRouteData = () => {
    if (!task || task.operator !== "trip_operator") {
      return null;
    }

    // Helper to check if an object (possibly nested or stringified) contains route data
    const hasRouteData = (obj: any, depth: number = 0): boolean => {
      if (!obj || depth > 3) return false;
      
      // Parse if stringified
      let data = obj;
      if (typeof obj === 'string') {
        try {
          data = JSON.parse(obj);
        } catch {
          return false;
        }
      }
      
      // Handle arrays - check each element
      if (Array.isArray(data)) {
        return data.some(item => hasRouteData(item, depth + 1));
      }
      
      // Check direct fields
      if (data.waypoints || data.Waypoints || 
          data.route_coordinates || data.RouteCoordinates ||
          data.route || data.Route || data.stops || data.Stops) {
        return true;
      }
      
      // Check nested structures (data/result/payload/output) and parse if needed
      const nestedPaths = ['data', 'result', 'payload', 'output'];
      for (const path of nestedPaths) {
        if (data[path]) {
          const nested = typeof data[path] === 'string' ? (() => {
            try { return JSON.parse(data[path]); } catch { return null; }
          })() : data[path];
          if (nested && hasRouteData(nested, depth + 1)) return true;
        }
      }
      
      return false;
    };

    // Find trip_route_calculation task execution
    // Look for tasks by name pattern or that have route calculation data
    const tripRouteCalc = taskExecutions.find(te => {
      // Check by name (case-insensitive)
      if (te.name && te.name.toLowerCase().includes("route_calculation")) {
        return true;
      }
      
      // Check if task has waypoints or route data in result (fallback for any naming)
      if (te.result && te.status === "completed") {
        if (hasRouteData(te.result)) return true;
      }
      
      return false;
    });

    if (!tripRouteCalc || !tripRouteCalc.result) {
      return null;
    }

    // Helper to recursively extract data from potentially nested or stringified result
    const extractData = (obj: any, keys: string[], depth: number = 0): any => {
      if (!obj || depth > 5) return null; // Prevent infinite recursion
      
      // Handle stringified JSON recursively
      let data = obj;
      if (typeof obj === 'string') {
        try {
          data = JSON.parse(obj);
          // Recursively process the parsed object
          return extractData(data, keys, depth + 1);
        } catch {
          return null;
        }
      }
      
      // Handle arrays
      if (Array.isArray(data)) {
        // Check if this array looks like coordinate/waypoint data
        // (array of arrays where inner arrays are numeric tuples)
        if (data.length > 0 && Array.isArray(data[0])) {
          const firstElement = data[0];
          // If first element is a 2+ element array of numbers, this is likely coordinate data
          if (firstElement.length >= 2 && 
              typeof firstElement[0] === 'number' && 
              typeof firstElement[1] === 'number') {
            return data; // Return the coordinate array
          }
        }
        
        // Otherwise, recurse into each element
        for (const item of data) {
          const result = extractData(item, keys, depth + 1);
          if (result) return result;
        }
        return null;
      }
      
      // Not an object - return null
      if (typeof data !== 'object' || data === null) {
        return null;
      }
      
      // Check direct keys first
      for (const key of keys) {
        if (data[key]) {
          const value = data[key];
          // If value is a string, try to parse it
          if (typeof value === 'string') {
            try {
              const parsed = JSON.parse(value);
              if (Array.isArray(parsed)) return parsed;
            } catch {
              // Not JSON, continue
            }
          }
          if (Array.isArray(value)) return value;
        }
      }
      
      // If no direct match, recursively explore ALL object properties
      for (const [propKey, propValue] of Object.entries(data)) {
        if (propValue === null || propValue === undefined) continue;
        
        // Parse if stringified
        let nested = propValue;
        if (typeof propValue === 'string') {
          try {
            nested = JSON.parse(propValue);
          } catch {
            continue; // Not JSON, skip this property
          }
        }
        
        // Recursively extract from nested object or array
        if (nested && (typeof nested === 'object' || Array.isArray(nested))) {
          const result = extractData(nested, keys, depth + 1);
          if (result) return result;
        }
      }
      
      return null;
    };

    // Extract waypoints and route_coordinates from result
    const waypoints = extractData(tripRouteCalc.result, ['waypoints', 'Waypoints', 'stops', 'Stops']);
    const routeCoordinates = extractData(tripRouteCalc.result, [
      'route_coordinates', 
      'RouteCoordinates', 
      'route', 
      'Route',
      'polyline',
      'Polyline'
    ]);

    // Validate waypoints is an array
    if (!waypoints || !Array.isArray(waypoints)) {
      return null;
    }

    return {
      waypoints,
      routeCoordinates: routeCoordinates && Array.isArray(routeCoordinates) ? routeCoordinates : undefined,
    };
  };

  const tripRouteData = getTripRouteData();

  // Extract customer location data for trip_stop tasks
  const getCustomerLocationData = () => {
    // Check if current task is trip_stop or trip_stop_operator
    if (!task || (task.operator !== "trip_stop" && task.operator !== "trip_stop_operator")) {
      return null;
    }

    // Extract customer coordinates from task.taskInputs.data.customer.coordinates
    try {
      let taskInputsData: any = task.taskInputs;
      
      console.log("trip_stop task.taskInputs:", taskInputsData);
      
      // Parse if string
      if (typeof taskInputsData === 'string') {
        taskInputsData = JSON.parse(taskInputsData);
      }

      // Ensure it's an object now
      if (typeof taskInputsData !== 'object' || taskInputsData === null) {
        console.log("task_inputs is not an object");
        return null;
      }

      // Navigate to data.customer.coordinates
      const data = taskInputsData.data;
      if (!data) {
        console.log("No data field in task_inputs");
        return null;
      }

      const customer = data.customer;
      if (!customer) {
        console.log("No customer field in data");
        return null;
      }

      const coordinates = customer.coordinates;
      if (!coordinates) {
        console.log("No coordinates found");
        return null;
      }

      let coordArray: [number, number];

      // Handle coordinates as string "lat,lon"
      if (typeof coordinates === 'string') {
        const parts = coordinates.split(',').map(s => s.trim());
        if (parts.length !== 2) {
          console.log("Invalid coordinate string format:", coordinates);
          return null;
        }
        const lat = parseFloat(parts[0]);
        const lon = parseFloat(parts[1]);
        if (isNaN(lat) || isNaN(lon)) {
          console.log("Cannot parse coordinates to numbers:", coordinates);
          return null;
        }
        coordArray = [lat, lon];
      } 
      // Handle coordinates as array [lat, lon]
      else if (Array.isArray(coordinates) && coordinates.length >= 2) {
        if (typeof coordinates[0] !== 'number' || typeof coordinates[1] !== 'number') {
          console.log("Coordinates array contains non-numbers:", coordinates);
          return null;
        }
        coordArray = [coordinates[0], coordinates[1]];
      } else {
        console.log("Invalid coordinates format:", coordinates);
        return null;
      }

      console.log("Successfully extracted customer location:", {
        coordinates: coordArray,
        customerName: customer.full_name || customer.company_name || customer.name
      });

      return {
        coordinates: coordArray,
        customerName: customer.full_name || customer.company_name || customer.name || undefined,
      };
    } catch (error) {
      console.error("Error extracting customer location:", error);
      return null;
    }
  };

  const customerLocationData = getCustomerLocationData();

  // Context for creating an order at a trip stop (customer + trip_stop from the task inputs)
  const getTripStopOrderContext = () => {
    if (!task || (task.operator !== "trip_stop" && task.operator !== "trip_stop_operator")) {
      return null;
    }
    try {
      let ti: any = task.taskInputs;
      if (typeof ti === "string") ti = JSON.parse(ti);
      const data = ti?.data;
      const customer = data?.customer;
      if (!customer?.uuid) return null;
      return {
        customerUuid: customer.uuid as string,
        customerName: (customer.company_name || customer.full_name || customer.name) as string | undefined,
        tripStopUuid: data?.trip_stop_uuid as string | undefined,
      };
    } catch {
      return null;
    }
  };
  const orderContext = getTripStopOrderContext();

  // A stop where a revenue-bearing order was written up is a sale, so say so.
  //
  // Shares its query key with the CustomerRecentOrders panel rendered below, so
  // this is the same cache entry and the same single request — and it refetches
  // on the ["/customer-order/"] invalidation CreateOrderDialog fires on success,
  // which is how the suggestion appears the moment an order is created without
  // anything having to poll.
  const { data: stopOrdersPage } = useQuery<any>({
    queryKey: ["/customer-order/", "recent", orderContext?.customerUuid],
    queryFn: async () => apiRequest(`/customer-order/?customer_uuid=${orderContext?.customerUuid}&per_page=50`),
    enabled: !!orderContext?.customerUuid,
  });
  const outcomeField = taskInputFields.find((f: any) => f?.type === 'select' && f?.label === 'outcome');
  const saleOption = findSaleOption(outcomeField?.options);
  const stopHasSale = hasRevenueOrderAtStop(
    stopOrdersPage?.orders || stopOrdersPage?.customer_orders,
    orderContext?.tripStopUuid,
  );
  // Remembers the suggestion this effect made, keyed by task execution, so
  // switching between stops cannot make one stop's suggestion look like the
  // other's deliberate choice.
  const lastAutoOutcome = useRef<{ exeUuid?: string; value: string } | null>(null);
  useEffect(() => {
    if (!outcomeField || !saleOption || !stopHasSale) return;
    // A completed stop is a record, not a draft. The web still allows editing one
    // (the submit button reads "update"), so without this an admin opening a past
    // visit just to read it would have its outcome silently rewritten to sale.
    if (selectedTaskExecution?.status === 'completed') return;
    // The react-hook-form key is the field's `name`, which for this field is NOT
    // its label: the descriptor is name "outcome -  النتيجة" (two spaces after the
    // dash — and stops created before that vintage carry a bare "outcome"), label
    // "outcome". Read it off the field rather than writing either one down.
    const key = outcomeField.name;
    const current = form.getValues(key as any);
    const ours = lastAutoOutcome.current;
    const untouched =
      !current ||
      (!!ours && ours.exeUuid === selectedTaskExecution?.uuid && current === ours.value);
    if (!untouched) return;
    if (current !== saleOption) {
      form.setValue(key as any, saleOption as any, { shouldDirty: false });
    }
    lastAutoOutcome.current = { exeUuid: selectedTaskExecution?.uuid, value: saleOption };
    // Deliberately NOT watching the outcome value itself — same reason as the trip
    // name above. A driver who overrides the suggestion keeps their choice: a stop
    // can carry an order and still honestly end in `interested:insufficient_funds`.
    // And nothing here ever CLEARS the field — a later zero-revenue order must not
    // wipe an outcome somebody already recorded.
  }, [outcomeField?.name, saleOption, stopHasSale, selectedTaskExecution?.uuid, selectedTaskExecution?.status]);

  // manual-stops mode: when checked on the start_trip form, hide the routing
  // inputs. service_areas intentionally stays visible: manual trips also carry
  // a service area (parity with the mobile app's start-trip form).
  const ROUTING_FIELD_NAMES = new Set([
    "start_warehouse_name", "end_warehouse_name", "start_point", "end_point",
    "customer_categories", "last_visit_threshold_days", "max_stops", "min_stops",
  ]);
  const manualStopsValue = form.watch("manual_stops" as any);
  // Top level deliberately: a FormField is a Controller and subscribes only
  // to its own name, so the strategy field would never re-render when a
  // service-area checkbox is ticked and the pool count would freeze.
  // `strategy` itself is NOT watched here — inside its own FormField
  // `formField.value` is already live, and a second subscription would
  // re-render this whole page on every strategy change for nothing.
  const serviceAreasValue = form.watch("service_areas" as any);
  const desiredStopsValue = form.watch("desired_stops" as any);
  const manualStopsChecked =
    task?.operator === "start_trip_operator" &&
    Array.isArray(manualStopsValue) && manualStopsValue.length > 0;
  const visibleTaskInputFields = manualStopsChecked
    ? taskInputFields.filter((f) => !ROUTING_FIELD_NAMES.has(f.name))
    : taskInputFields;

  // ad-hoc stops can be added while the trip is UNDER WAY — started (4th step
  // done; before that the trip is only PLANNED and the backend refuses the
  // stop) and not yet finished
  const tripFinished = taskExecutions.some(
    (te: any) => (te.operator || te.task?.operator) === "trip_finish_operator" && te.status === "completed"
  );
  const canAddStop = tripStarted && !tripFinished;

  // Finishing a trip under way. The finish_trip step completes only once no
  // stop is open (the server refuses it before), so while any stop is still
  // to visit the way out is skip and finish — offered in every case the plain
  // finish is not, including a run whose finish step never unblocked.
  const openStopCount = taskExecutions.filter(
    (te) =>
      te.operator === "trip_stop_operator" &&
      (te.status === "not_started" || te.status === "in_progress"),
  ).length;
  const canPlainFinish = finishTaskExecution?.status === "in_progress" && openStopCount === 0;
  const canSkipAndFinish =
    canAddStop && workflowExecution?.status === "in_progress" && !canPlainFinish;
  // an upcoming or current stop of a trip under way; the server also refuses
  // one with an outcome, order, payment or stock movement recorded at it
  const canRemoveSelectedStop =
    canAddStop &&
    workflowExecution?.status === "in_progress" &&
    selectedTaskExecution?.operator === "trip_stop_operator" &&
    (selectedTaskExecution.status === "not_started" || selectedTaskExecution.status === "in_progress");

  const renderFormField = (field: TaskInputField) => {
    const key = field.name;

    switch (field.type) {
      case 'select': {
        // the setup form's strategy dropdown carries a builder entry: picking
        // it opens the create-strategy modal instead of selecting a value
        const isStrategyField =
          task?.operator === 'start_trip_operator' && field.name === 'strategy';
        const offerCreateStrategy = isStrategyField && canCreateStrategy;
        return (
          <FormField
            key={key}
            control={form.control}
            name={key as any}
            render={({ field: formField }) => {
              // the saved strategy currently selected, if any — derived from the
              // controlled value so the edit button follows the selection
              const editableSelectedStrategy = isStrategyField
                ? strategyByName.get(String(formField.value ?? '').toLowerCase())
                : undefined;
              return (
              <FormItem>
                <FormLabel>
                  {tef(field.name)} {field.required && <span className="text-red-500">*</span>}
                </FormLabel>
                <div className="flex items-center gap-2">
                <div className="flex-1">
                <Select
                  onValueChange={(value) => {
                    if (offerCreateStrategy && value === CREATE_STRATEGY_SENTINEL) {
                      setEditingStrategy(null); // create, not edit
                      setStrategyDialogOpen(true);
                      return; // keep the current selection
                    }
                    formField.onChange(value);
                  }}
                  value={formField.value}
                >
                  <FormControl>
                    <SelectTrigger data-testid={`select-${key}`}>
                      <SelectValue placeholder={field.placeholder || t('workflows.selectAnOption')} />
                    </SelectTrigger>
                  </FormControl>
                  <SelectContent>
                    {field.options?.map((option) => (
                      <SelectItem key={option} value={option}>
                        {te(option)}
                      </SelectItem>
                    ))}
                    {offerCreateStrategy && (
                      <SelectItem value={CREATE_STRATEGY_SENTINEL} data-testid="create-strategy-option">
                        {t('workflows.createStrategyOption')}
                      </SelectItem>
                    )}
                  </SelectContent>
                </Select>
                </div>
                {/* Edits the SELECTED strategy. Deliberately not a pencil
                    inside each dropdown row: the shared SelectItem wraps its
                    children in Radix's ItemText, which is mirrored into the
                    collapsed trigger (the icon would reappear there as a dead
                    control), and a button inside a listbox option cannot take
                    keyboard focus. Beside the field it is a real focusable
                    control that works for mouse and keyboard alike. */}
                {isStrategyField && canUpdateStrategy && editableSelectedStrategy && (
                  <Button
                    type="button"
                    variant="outline"
                    size="icon"
                    aria-label={t('workflows.editStrategyTitle')}
                    title={t('workflows.editStrategyTitle')}
                    data-testid="edit-selected-strategy"
                    onClick={() => {
                      setEditingStrategy(editableSelectedStrategy);
                      setStrategyDialogOpen(true);
                    }}
                  >
                    <Pencil className="h-4 w-4" />
                  </Button>
                )}
                </div>
                {isStrategyField && (
                  <StrategyPoolPreview
                    strategy={String(formField.value ?? "")}
                    serviceAreas={Array.isArray(serviceAreasValue) ? serviceAreasValue : []}
                    desiredStops={desiredStopsValue}
                    taskCompleted={selectedTaskExecution?.status === "completed"}
                  />
                )}
                <FormMessage />
              </FormItem>
              );
            }}
          />
        );
      }

      case 'checklist':
        return (
          <FormField
            key={key}
            control={form.control}
            name={key as any}
            render={() => (
              <FormItem>
                <FormLabel>
                  {tef(field.name)} {field.required && <span className="text-red-500">*</span>}
                </FormLabel>
                <div className="space-y-2">
                  {field.options?.map((option) => (
                    <FormField
                      key={option}
                      control={form.control}
                      name={key as any}
                      render={({ field: formField }) => (
                        <FormItem className="flex items-center space-x-2 rtl:space-x-reverse">
                          <FormControl>
                            <Checkbox
                              data-testid={`checkbox-${key}-${option}`}
                              checked={Array.isArray(formField.value) && (formField.value as string[]).includes(option)}
                              onCheckedChange={(checked) => {
                                const current = Array.isArray(formField.value) ? (formField.value as string[]) : [];
                                if (checked) {
                                  // a single-pick checklist (multiple=false, e.g. the
                                  // trip's assigned_date) replaces the selection —
                                  // appending would submit two dates and be refused
                                  formField.onChange(field.multiple === false ? [option] : [...current, option]);
                                } else {
                                  formField.onChange(current.filter((v: string) => v !== option));
                                }
                              }}
                            />
                          </FormControl>
                          <FormLabel className="font-normal">{te(option)}</FormLabel>
                        </FormItem>
                      )}
                    />
                  ))}
                </div>
                <FormMessage />
              </FormItem>
            )}
          />
        );

      case 'radio':
        return (
          <FormField
            key={key}
            control={form.control}
            name={key as any}
            render={({ field: formField }) => (
              <FormItem>
                <FormLabel>
                  {tef(field.name)} {field.required && <span className="text-red-500">*</span>}
                </FormLabel>
                <FormControl>
                  <RadioGroup
                    onValueChange={formField.onChange}
                    value={formField.value}
                    data-testid={`radio-${key}`}
                  >
                    {field.options?.map((option) => (
                      <div key={option} className="flex items-center space-x-2 rtl:space-x-reverse">
                        <RadioGroupItem value={option} id={`${key}-${option}`} />
                        <Label htmlFor={`${key}-${option}`}>{te(option)}</Label>
                      </div>
                    ))}
                  </RadioGroup>
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
        );

      case 'number':
        return (
          <FormField
            key={key}
            control={form.control}
            name={key as any}
            render={({ field: formField }) => (
              <FormItem>
                <FormLabel>
                  {tef(field.name)} {field.required && <span className="text-red-500">*</span>}
                </FormLabel>
                <FormControl>
                  <Input
                    type="number"
                    placeholder={field.placeholder}
                    min={field.min}
                    max={field.max}
                    data-testid={`input-${key}`}
                    {...formField}
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
        );

      case 'date':
        return (
          <FormField
            key={key}
            control={form.control}
            name={key as any}
            render={({ field: formField }) => (
              <FormItem>
                <FormLabel>
                  {tef(field.name)} {field.required && <span className="text-red-500">*</span>}
                </FormLabel>
                <FormControl>
                  <Input
                    type="date"
                    data-testid={`input-${key}`}
                    {...formField}
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
        );

      case 'time':
        return (
          <FormField
            key={key}
            control={form.control}
            name={key as any}
            render={({ field: formField }) => (
              <FormItem>
                <FormLabel>
                  {tef(field.name)} {field.required && <span className="text-red-500">*</span>}
                </FormLabel>
                <FormControl>
                  <Input
                    type="time"
                    data-testid={`input-${key}`}
                    {...formField}
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
        );

      case 'email':
        return (
          <FormField
            key={key}
            control={form.control}
            name={key as any}
            render={({ field: formField }) => (
              <FormItem>
                <FormLabel>
                  {tef(field.name)} {field.required && <span className="text-red-500">*</span>}
                </FormLabel>
                <FormControl>
                  <Input
                    type="email"
                    placeholder={field.placeholder}
                    data-testid={`input-${key}`}
                    {...formField}
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
        );

      case 'password':
        return (
          <FormField
            key={key}
            control={form.control}
            name={key as any}
            render={({ field: formField }) => (
              <FormItem>
                <FormLabel>
                  {tef(field.name)} {field.required && <span className="text-red-500">*</span>}
                </FormLabel>
                <FormControl>
                  <Input
                    type="password"
                    placeholder={field.placeholder}
                    data-testid={`input-${key}`}
                    {...formField}
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
        );

      case 'file_upload':
        return (
          <FormField
            key={key}
            control={form.control}
            name={key as any}
            render={({ field: formField }) => (
              <FormItem>
                <FormLabel>
                  {tef(field.name)} {field.required && <span className="text-red-500">*</span>}
                </FormLabel>
                <FormControl>
                  <Input
                    type="file"
                    multiple={field.multiple}
                    accept={field.accept}
                    data-testid={`input-${key}`}
                    onChange={(e) => formField.onChange(e.target.files)}
                  />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
        );

      default:
        return (
          <FormField
            key={key}
            control={form.control}
            name={key as any}
            render={({ field: formField }) => (
              <FormItem>
                <FormLabel>
                  {tef(field.name)} {field.required && <span className="text-red-500">*</span>}
                </FormLabel>
                <FormControl>
                  {field.rows && field.rows > 1 ? (
                    <Textarea
                      placeholder={field.placeholder}
                      rows={field.rows}
                      data-testid={`textarea-${key}`}
                      {...formField}
                    />
                  ) : (
                    <Input
                      type="text"
                      placeholder={field.placeholder}
                      data-testid={`input-${key}`}
                      {...formField}
                    />
                  )}
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
        );
    }
  };

  const isLoading = executionLoading;

  return (
    <AppLayout>
      <div className="flex-1 overflow-auto p-4 lg:p-6">
        <div className="container mx-auto space-y-6">
          {/* Header */}
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-4">
              <Link href={`/workflow-execution/${workflowUuid}`}>
                <Button variant="ghost" size="sm" data-testid="button-back">
                  <ArrowLeft className="h-4 w-4 me-2" />
                  {t('common.back')}
                </Button>
              </Link>
              <div>
                <h1 className="text-3xl font-bold text-gray-900 dark:text-white">
                  {t('nav.workflowExecution')}
                </h1>
                {workflowExecution && (
                  <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">
                    {workflowExecution.name || workflowExecution.uuid}
                  </p>
                )}
              </div>
            </div>
            {workflowExecution && (
              <div className="flex items-center gap-3">
                {workflowExecution.status !== "completed" && 
                 workflowExecution.status !== "cancelled" && 
                 workflowExecution.status !== "failed" && (
                  <Button
                    variant="destructive"
                    size="sm"
                    onClick={() => setShowCancelDialog(true)}
                    disabled={cancelExecutionMutation.isPending}
                    data-testid="button-cancel-execution"
                  >
                    <Ban className="h-4 w-4 me-2" />
                    {cancelExecutionMutation.isPending ? t('workflows.cancelling') : t('workflows.cancelExecution')}
                  </Button>
                )}
                {isAdmin && (
                  <Button
                    variant="outline"
                    size="sm"
                    className="text-red-600 border-red-200 hover:bg-red-50"
                    onClick={() => setShowDeleteDialog(true)}
                    disabled={deleteExecutionMutation.isPending}
                    data-testid="button-delete-execution"
                  >
                    <Trash2 className="h-4 w-4 me-2" />
                    {deleteExecutionMutation.isPending ? t('common.deleting') : t('common.delete')}
                  </Button>
                )}
                <Badge variant={getStatusBadgeVariant(workflowExecution.status)}>
                  {te(workflowExecution.status)}
                </Badge>
              </div>
            )}
          </div>

          <AlertDialog open={showDeleteDialog} onOpenChange={setShowDeleteDialog}>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>{t('workflows.deleteExecutionTitle')}</AlertDialogTitle>
                <AlertDialogDescription>
                  {t('workflows.deleteExecutionDesc')}
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel data-testid="button-cancel-delete-execution">{t('common.cancel')}</AlertDialogCancel>
                <AlertDialogAction
                  className="bg-red-600 hover:bg-red-700"
                  disabled={deleteExecutionMutation.isPending}
                  onClick={() => deleteExecutionMutation.mutate()}
                  data-testid="button-confirm-delete-execution"
                >
                  {t('common.delete')}
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>

          {isLoading ? (
            <div className="flex justify-center items-center h-64">
              <Loader2 className="h-8 w-8 animate-spin text-gray-400" />
            </div>
          ) : executionError || !workflowExecution ? (
            <Card>
              <CardContent className="pt-6 text-center space-y-3">
                <AlertCircle className="h-10 w-10 text-gray-400 mx-auto" />
                <p className="font-medium text-gray-900 dark:text-gray-100">
                  {t('workflows.executionLoadError')}
                </p>
                <p className="text-sm text-gray-500" data-testid="text-execution-not-found">
                  {t('workflows.executionLoadErrorDesc')}
                  {executionError ? ` (${executionError.message})` : ""}
                </p>
                <Link href={`/workflow-execution/${workflowUuid}`}>
                  <Button variant="outline" data-testid="button-back-to-executions">
                    <ArrowLeft className="h-4 w-4 me-2" />
                    {t('workflows.backToExecutions')}
                  </Button>
                </Link>
              </CardContent>
            </Card>
          ) : (
            <>
              {/* Workflow Execution Info */}
              {workflowExecution && (
                <Card>
                  <CardHeader>
                    <CardTitle>{t('workflows.executionDetails')}</CardTitle>
                  </CardHeader>
                  <CardContent className="grid grid-cols-2 md:grid-cols-4 gap-4">
                    <div>
                      <p className="text-sm text-gray-500 dark:text-gray-400">{t('workflows.started')}</p>
                      <p className="font-medium">{formatDate(workflowExecution.start_time)}</p>
                    </div>
                    <div>
                      <p className="text-sm text-gray-500 dark:text-gray-400">{t('workflows.ended')}</p>
                      <p className="font-medium">{formatDate(workflowExecution.end_time)}</p>
                    </div>
                    <div>
                      <p className="text-sm text-gray-500 dark:text-gray-400">{t('workflows.createdBy')}</p>
                      <p className="font-medium">{workflowExecution.created_by_uuid || t('workflows.na')}</p>
                    </div>
                    <div>
                      <p className="text-sm text-gray-500 dark:text-gray-400">{t('common.status')}</p>
                      <p className="font-medium">{te(workflowExecution.status)}</p>
                    </div>
                  </CardContent>
                </Card>
              )}

              {/* Task Execution Progress */}
              <Card>
                <CardHeader>
                  <div className="flex justify-between items-center">
                    <CardTitle>{t('workflows.taskExecutionProgress')}</CardTitle>
                    <div className="flex items-center gap-3">
                      <CreateRoutingStrategyDialog
                        open={strategyDialogOpen}
                        onOpenChange={(next) => {
                          setStrategyDialogOpen(next);
                          if (!next) setEditingStrategy(null);
                        }}
                        editing={editingStrategy}
                        onSaved={async (strategyName, previousName) => {
                          // the dropdown's options come from the task read
                          // (enriched server-side) and the edit button from the
                          // strategy list — refresh BOTH before touching the
                          // selection, so the value being set exists as an item
                          const current = String(form.getValues("strategy" as any) ?? "");
                          await Promise.all([
                            queryClient.refetchQueries({
                              queryKey: ["/task/", selectedTaskExecution?.task_uuid],
                            }),
                            queryClient.refetchQueries({ queryKey: ["/routing-strategy/"] }),
                          ]);
                          // Select the saved name only when it is this trip's
                          // business: a fresh create (the dispatcher asked for
                          // it), or a rename of the strategy already selected.
                          // Editing any OTHER strategy must not silently switch
                          // the trip onto it.
                          const renamedTheSelectedOne =
                            !!previousName && previousName.toLowerCase() === current.toLowerCase();
                          if (!previousName || renamedTheSelectedOne) {
                            form.setValue("strategy" as any, strategyName, { shouldValidate: true });
                          }
                        }}
                      />
                      {canAddStop && (
                        <AddStopDialog
                          workflowExecutionUuid={executionUuid}
                          onCreated={(teUuid) => setSelectedTaskExecutionUuid(teUuid)}
                        />
                      )}
                      {/* trip-level cost (fuel, tolls, a meal) — belongs to the
                          run as a whole, not to any single stop */}
                      <CreateTripExpenseDialog workflowExecutionUuid={executionUuid} />
                      <span className="text-sm text-gray-500">
                        {t('workflows.percentComplete', { percent: Math.round(calculateProgress()) })}
                      </span>
                    </div>
                  </div>
                </CardHeader>
                <CardContent>
                  <TaskExecutionProgress
                    taskExecutions={taskExecutions}
                    selectedTaskExecutionUuid={selectedTaskExecutionUuid}
                    onSelectTaskExecution={setSelectedTaskExecutionUuid}
                  />
                  {/* at the end of the stops, as on the app's stops sheet —
                      not beside Cancel Execution in the header, which ends
                      the run without finishing it */}
                  {canSkipAndFinish && (
                    <div className="mt-2 flex flex-wrap items-center justify-end gap-3 border-t pt-4">
                      {openStopCount > 0 && (
                        <span className="text-sm text-gray-500" data-testid="text-open-stop-count">
                          {openStopCount === 1
                            ? t('workflows.skipAndFinishOpenStopsOne')
                            : t('workflows.skipAndFinishOpenStops', { count: openStopCount })}
                        </span>
                      )}
                      <Button
                        variant="outline"
                        size="sm"
                        className="text-red-600 border-red-200 hover:bg-red-50"
                        onClick={() => setShowSkipFinishDialog(true)}
                        disabled={skipAndFinishMutation.isPending}
                        data-testid="button-skip-finish-trip"
                      >
                        {skipAndFinishMutation.isPending ? (
                          <Loader2 className="me-2 h-4 w-4 animate-spin" />
                        ) : (
                          <SkipForward className="me-2 h-4 w-4 rtl:rotate-180" />
                        )}
                        {skipAndFinishMutation.isPending
                          ? t('workflows.skipAndFinishing')
                          : t('workflows.skipAndFinishTrip')}
                      </Button>
                    </div>
                  )}
                </CardContent>
              </Card>

              {/* Selected Task Execution Form */}
              {selectedTaskExecution && (
                <Card>
                  <CardHeader>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <CardTitle>
                        {selectedTaskExecution.name || t('workflows.taskExecution')}
                      </CardTitle>
                      {canRemoveSelectedStop && (
                        <RemoveStopButton
                          workflowExecutionUuid={executionUuid}
                          taskExecutionUuid={selectedTaskExecution.uuid}
                          onRemoved={(currentUuid) => setSelectedTaskExecutionUuid(currentUuid)}
                        />
                      )}
                    </div>
                    <p className="text-sm text-gray-500">
                      {selectedTaskExecution.status === "completed" ? (
                        t('workflows.taskCompletedMessage')
                      ) : selectedTaskExecution.status === "failed" ? (
                        <span className="text-red-500">
                          {t('workflows.taskFailed', { error: selectedTaskExecution.error_message || t('workflows.unknownError') })}
                        </span>
                      ) : (
                        t('workflows.completeFormMessage')
                      )}
                    </p>
                  </CardHeader>
                  <CardContent>
                    {/* The trip step's map. BEFORE the driver starts, this is a
                        preview: pins only, because the driving path is worked
                        out from their real position the moment they hit Start.
                        Afterwards the stored path exists and is drawn. */}
                    {tripRouteData && (
                      <div className="mb-6">
                        <h3 className="text-lg font-semibold mb-3 text-gray-900 dark:text-white">
                          {tripStarted ? t('workflows.tripRoute') : t('workflows.tripPreview')}
                        </h3>
                        {!tripStarted && (
                          <p className="text-sm text-gray-500 dark:text-gray-400 mb-3" data-testid="text-trip-preview-hint">
                            {tripRouteData.waypoints.length === 1
                              ? t('workflows.tripPreviewHintOne')
                              : t('workflows.tripPreviewHint', {
                                  count: String(tripRouteData.waypoints.length),
                                })}
                          </p>
                        )}
                        <TripOperatorMap
                          waypoints={tripRouteData.waypoints}
                          routeCoordinates={tripRouteData.routeCoordinates}
                          /* Draw a line only when a REAL road path exists. It is
                             written by the re-sort against the driver's position
                             after they start; until then (and on a trip started
                             from the web, where nothing re-sorts) there is none,
                             and this component would otherwise join the stops
                             with straight lines that read as a planned route. */
                          pointsOnly={(tripRouteData.routeCoordinates?.length ?? 0) === 0}
                        />
                      </div>
                    )}

                    {/* Customer Location Map for trip_stop */}
                    {customerLocationData && (
                      <div className="mb-6">
                        <h3 className="text-lg font-semibold mb-3 text-gray-900 dark:text-white">
                          {t('workflows.customerLocation')}
                        </h3>
                        <CustomerLocationMap
                          coordinates={customerLocationData.coordinates}
                          customerName={customerLocationData.customerName}
                        />
                      </div>
                    )}

                    {/* Recent order history + create an order for this trip stop's customer */}
                    {orderContext && (
                      <div className="mb-6">
                        <CustomerRecentOrders customerUuid={orderContext.customerUuid} tripStopUuid={orderContext.tripStopUuid} />
                        <CreateOrderDialog
                          customerUuid={orderContext.customerUuid}
                          customerName={orderContext.customerName}
                          tripStopUuid={orderContext.tripStopUuid}
                        />
                      </div>
                    )}

                    <Form {...form}>
                      <form onSubmit={form.handleSubmit(handleTaskComplete)} className="space-y-6">
                        {visibleTaskInputFields.length > 0 ? (
                          visibleTaskInputFields.map((field) => renderFormField(field))
                        ) : (
                          <div className="text-center text-gray-500 py-4">
                            {t('workflows.noInputFields')}
                          </div>
                        )}

                        <Button
                          type="submit"
                          disabled={
                            completeTaskMutation.isPending ||
                            selectedTaskExecution.status === "failed"
                          }
                          data-testid="button-complete-task"
                        >
                          {completeTaskMutation.isPending ? (
                            <>
                              <Loader2 className="me-2 h-4 w-4 animate-spin" />
                              {selectedTaskExecution.status === "completed" ? t('common.updating') : t('workflows.completing')}
                            </>
                          ) : selectedTaskExecution.status === "completed" ? (
                            t('workflows.updateTask')
                          ) : task?.operator === "trip_operator" ? (
                            /* the 4th step is not "completing a task": it flips
                               the trip from planned to under way, and starts
                               per-trip location tracking */
                            t('workflows.startTrip')
                          ) : (
                            t('workflows.completeTask')
                          )}
                        </Button>
                      </form>
                    </Form>

                    {/* below the result/notes form: how earlier visits to this
                        customer ended, paginated (mirrors the app's stop screen) */}
                    {orderContext && (
                      <TripStopVisitHistory
                        customerUuid={orderContext.customerUuid}
                        excludeTripStopUuid={orderContext.tripStopUuid}
                      />
                    )}
                  </CardContent>
                </Card>
              )}
            </>
          )}
        </div>
      </div>

      {/* Cancel Execution Confirmation Dialog */}
      <AlertDialog open={showCancelDialog} onOpenChange={setShowCancelDialog}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t('workflows.cancelExecutionTitle')}</AlertDialogTitle>
            <AlertDialogDescription>
              {t('workflows.cancelExecutionDesc')}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="button-cancel-dialog-close">
              {t('workflows.noKeepRunning')}
            </AlertDialogCancel>
            <AlertDialogAction
              onClick={handleCancelExecution}
              disabled={cancelExecutionMutation.isPending}
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              data-testid="button-cancel-dialog-confirm"
            >
              {cancelExecutionMutation.isPending ? t('workflows.cancelling') : t('workflows.yesCancelExecution')}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      {/* Skip and Finish Trip Confirmation Dialog */}
      <AlertDialog open={showSkipFinishDialog} onOpenChange={setShowSkipFinishDialog}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t('workflows.skipAndFinishTitle')}</AlertDialogTitle>
            <AlertDialogDescription>
              {openStopCount === 0
                ? t('workflows.skipAndFinishDescNone')
                : openStopCount === 1
                  ? t('workflows.skipAndFinishDescOne')
                  : t('workflows.skipAndFinishDesc', { count: openStopCount })}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="button-cancel-skip-finish">
              {t('common.cancel')}
            </AlertDialogCancel>
            <AlertDialogAction
              onClick={() => skipAndFinishMutation.mutate()}
              disabled={skipAndFinishMutation.isPending}
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              data-testid="button-confirm-skip-finish"
            >
              {t('workflows.skipAndFinishConfirm')}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </AppLayout>
  );
}
