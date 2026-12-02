

from datetime import datetime, timedelta
from enum import Enum
from typing import Optional

from app.domains.task_execution.workflow_operators.operator_interface import OperatorInterface
from app.dto.task_execution import TaskExecutionComplete
from pydantic import BaseModel, ConfigDict, model_validator
from app.entrypoint.routes.common.errors import BadRequestError
from app.dto.workflow_execution import (
    WorkflowStatus
)
from app.adapters.unit_of_work.sqlalchemy_unit_of_work import SqlAlchemyUnitOfWork
from app.domains.trip.domain import TripDomain
from app.dto.task_execution import OperatorType
from app.dto.trip import TripCreate, TripStatus

from app.domains.task.domain import TaskDomain
from app.domains.trip_stop.domain import TripStopDomain
from app.dto.task import TaskCreate, TaskInput
from app.dto.task_execution import TaskExecutionCreate
from app.dto.trip import TripData, InventoryInput
from app.dto.trip_stop import TripStopCreate, TripStopOrigin, TripStopStatus
from app.utils.geom_utils import wkt_or_wkb_to_lat_lon
from app.dto.customer import CustomerRead

from app.dto.task import FieldType

from app.dto.task import TaskInputField


class TripStopOutcome(str, Enum):
    """What came of a stop, as "<key> - <arabic>".

    The WHOLE string is what lands in `trip_stop.outcome`, so these values are
    data, not labels: editing one orphans every row already written with it. The
    key's prefix before ':' is the family, and the customer analytics filter
    matches on it (`ilike 'prefix%'`), so a new family needs an option there too.
    """
    # with arabic translation
    SALE = "sale - تم البيع"
    INTERESTED_HAVE_INVENTORY = "interested:have_inventory - مهتم: لديه مخزون"
    INTERESTED_NEEDS_BETTER_PRICE = "interested:needs_better_price - مهتم: يحتاج إلى سعر أفضل"
    # wants the goods but cannot pay today — interested, not a refusal
    INTERESTED_INSUFFICIENT_FUNDS = "interested:insufficient_funds - مهتم: السيولة غير كافية"
    # flag to visit sooner next round
    INTERESTED_PRIORITIZE_NEXT_VISIT = "interested:prioritize_next_visit - مهتم: إعطاء الأولوية للزيارة القادمة"
    NOT_INTERESTED_COMPETITOR = "not_interested:competitors_product - غير مهتم: منتج المنافس"
    NOT_INTERESTED_BAD_PRODUCT = "not_interested:bad_product - غير مهتم: منتج سيئ"
    NOT_INTERSTED_PRICE_TOO_HIGH = "not_interested:price_too_high - غير مهتم: السعر مرتفع جدًا"
    NOT_INTERESTED_OTHER = "not_interested:other - غير مهتم: أخرى"
    SKIPPED_CUSTOMER_NOT_AVAILABLE = "skipped:customer_not_available - تم التخطي: العميل غير متاح"
    SKIPPED_VEHICLE_BREAKDOWN = "skipped:vehicle_breakdown - تم التخطي: عطل في المركبة"
    SKIPPED_NO_PARKING = "skipped:no_parking - تم التخطي: لا يوجد موقف"
    SKIPPED_NO_TIME = "skipped:no_time - تم التخطي: لا يوجد وقت"
    SKIPPED_OTHER = "skipped:other - تم التخطي: أخرى"
    # its own family: a verdict about the customer, not a reason they declined.
    # Records the visit only — nothing stops this customer being sold to again.
    BLACKLIST = "blacklist - القائمة السوداء"


def current_outcome_options() -> list[str]:
    """The live outcome list, in enum order. The options are baked into each
    trip-stop task at trip creation, so a trip already in flight keeps whatever
    list existed then; the task read path serves this instead, so web and app
    always show the current enum rather than a stale snapshot."""
    return [outcome.value for outcome in TripStopOutcome]



class CreateTripOperatorSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pass


def create_trip_stop_with_task(
    uow: SqlAlchemyUnitOfWork,
    workflow_execution,
    customer,
    created_by_uuid: Optional[str],
    index: int,
    depends_on: list,
    parent_task_execution_uuid: Optional[str],
    origin: TripStopOrigin,
):
    """Create a trip stop for a customer plus its trip_stop_operator task and
    task execution, and link them together. Used both for routed stops
    (pre-created by CreateTripOperator) and ad-hoc manual stops added mid-trip."""
    from app.domains.task_execution.domain import TaskExecutionDomain

    trip = workflow_execution.trips[0]
    trip_stop = TripStopDomain.create_trip_stop(
        uow=uow,
        payload=TripStopCreate(
            created_by_uuid=created_by_uuid,
            trip_uuid=trip.uuid,
            coordinates=wkt_or_wkb_to_lat_lon(customer.coordinates),
            customer_uuid=customer.uuid,
            status=TripStopStatus.IN_PROGRESS.value,
            index=index,
        )
    )
    # set here, not through TripStopCreate, so no API caller can label a stop's origin
    uow.trip_stop_repository.find_one(uuid=trip_stop.uuid).origin = origin.value

    task_input = TaskInput(
        data={"trip_stop_uuid": trip_stop.uuid,
              "customer": CustomerRead.from_orm(customer).model_dump(mode='json')
              },
        fields=[
            TaskInputField(
                name="outcome -  النتيجة",
                label="outcome",
                type=FieldType.SELECT,
                required=True,
                options=[outcome.value for outcome in TripStopOutcome]
            ),
            TaskInputField(
                name="notes - ملاحظات",
                label="notes",
                type=FieldType.TEXT,
                required=False,
            ),
        ]
    )

    task_create = TaskDomain.create_task(
        uow=uow,
        payload=TaskCreate(
            # index suffix keeps names unique even when the same customer is
            # visited twice in one trip (dependency chains reference names)
            name=f"trip_stop_{customer.company_name}:{customer.uuid}:{index}",
            created_by_uuid=created_by_uuid,
            workflow_uuid=None,
            parent_task_uuid=None,
            operator=OperatorType.TRIP_STOP_OPERATOR.value,
            task_inputs=task_input,
            depends_on=[],
            callback_fns=[],
        )
    )

    task_execution = TaskExecutionDomain.create_task_execution(
        uow=uow,
        payload=TaskExecutionCreate(
            status=WorkflowStatus.NOT_STARTED.value if depends_on else WorkflowStatus.IN_PROGRESS.value,
            depends_on=depends_on,
            start_time=datetime.now() if not depends_on else None,
            task_uuid=task_create.uuid,
            workflow_execution_uuid=workflow_execution.uuid,
            created_by_uuid=created_by_uuid,
            parent_task_execution_uuid=parent_task_execution_uuid,
        ))

    trip_stop_model = uow.trip_stop_repository.find_one(uuid=trip_stop.uuid)
    trip_stop_model.task_execution_uuid = task_execution.uuid
    uow.trip_stop_repository.save(trip_stop_model, commit=False)
    return task_create, task_execution


def create_finish_trip_task(
    uow: SqlAlchemyUnitOfWork,
    workflow_execution,
    created_by_uuid: Optional[str],
    depends_on: list,
    parent_task_execution_uuid: Optional[str],
):
    """Create the explicit finish-trip task: snapshots end inventory and marks
    the trip completed. Keeps the workflow open while ad-hoc stops are added."""
    from app.domains.task_execution.domain import TaskExecutionDomain

    task_input = TaskInput(
        data={},
        fields=[
            TaskInputField(
                name="notes - ملاحظات",
                label="notes",
                type=FieldType.TEXT,
                required=False,
            ),
        ]
    )
    task_create = TaskDomain.create_task(
        uow=uow,
        payload=TaskCreate(
            name="finish_trip",
            created_by_uuid=created_by_uuid,
            workflow_uuid=None,
            parent_task_uuid=None,
            operator=OperatorType.TRIP_FINISH_OPERATOR.value,
            task_inputs=task_input,
            depends_on=[],
            callback_fns=[],
        )
    )
    task_execution = TaskExecutionDomain.create_task_execution(
        uow=uow,
        payload=TaskExecutionCreate(
            status=WorkflowStatus.NOT_STARTED.value if depends_on else WorkflowStatus.IN_PROGRESS.value,
            depends_on=depends_on,
            start_time=datetime.now() if not depends_on else None,
            task_uuid=task_create.uuid,
            workflow_execution_uuid=workflow_execution.uuid,
            created_by_uuid=created_by_uuid,
            parent_task_execution_uuid=parent_task_execution_uuid,
        ))
    return task_create, task_execution


class CreateTripOperator(OperatorInterface):

    def execute(self,uow:SqlAlchemyUnitOfWork,
                payload:TaskExecutionComplete,
                parameter: Optional[dict] = None,
                *args, **kwargs):
        from app.domains.task_execution.domain import TaskExecutionDomain

        # load the operator schema
        operator_schema = CreateTripOperatorSchema()

        task_exe = uow.task_execution_repository.find_one(uuid=payload.uuid)
        if not task_exe:
            raise BadRequestError(f"TaskExecution not found with uuid: {payload.uuid}")
        self.task_exe = task_exe
        self.all_tasks_executions = task_exe.workflow_execution.task_executions

        vehicle_plate = self.get_vehicle_plate()
        vehicle = uow.vehicle_repository.find_one(plate_number=vehicle_plate, is_deleted=False)
        if not vehicle:
            raise BadRequestError(f"Vehicle not found with plate number: {vehicle_plate}")

        # warehouses were inputs of the LEGACY routed form only; manual trips
        # and the 2026-08 priority strategies have none (the new form dropped
        # the fields), so only a legacy_cluster execution demands them
        start_warehouse = None
        end_warehouse = None
        if self.resolved_strategy() == "legacy_cluster":
            start_warehouse_name = self.get_start_warehouse_name()
            start_warehouse = uow.warehouse_repository.find_one(name=start_warehouse_name)
            if not start_warehouse:
                raise BadRequestError(f"Start Warehouse not found with name: {start_warehouse_name}")
            end_warehouse_name = self.get_end_warehouse_name()
            end_warehouse = uow.warehouse_repository.find_one(name=end_warehouse_name)
            if not end_warehouse:
                raise BadRequestError(f"End Warehouse not found with name: {end_warehouse_name}")

        service_area_names = self.get_service_areas()
        # create trip
        TripDomain.create_trip(uow=uow,
                               payload=TripCreate(
                                   name=self.get_trip_name(),
                                   created_by_uuid=payload.completed_by_uuid,
                                   vehicle_uuid=vehicle.uuid,
                                   # PLANNED, not in progress: the trip exists so
                                   # stops can be laid out, but nobody has set
                                   # off yet. TripOperator (the 4th step) is what
                                   # starts it — which is also what makes per-trip
                                   # location tracking begin, since the ingest
                                   # only stamps pings for in-progress trips.
                                   status=TripStatus.PLANNED.value,
                                   start_warehouse_uuid=start_warehouse.uuid if start_warehouse else None,
                                   end_warehouse_uuid=end_warehouse.uuid if end_warehouse else None,
                                   # stamped when the trip actually starts
                                   # (TripOperator), so the location playback
                                   # window covers driving rather than planning
                                   start_time=None,
                                   service_area_names = service_area_names or [],
                                   workflow_execution_uuid=task_exe.workflow_execution.uuid,
                               ))

        # The opening stock snapshot is NOT taken here. The trip is only planned
        # at this point — the van gets loaded between planning and setting off,
        # so a snapshot now would record an empty van, and every trip-summary
        # reading the planned trip would report that stock as "loaded". It is
        # taken when the trip actually starts (TripOperator).
        trip = task_exe.workflow_execution.trips[0]

        # create trip stops (routed mode; manual mode has no pre-computed customers)
        created_task_names = []
        for i,customer_uuid in enumerate(self.get_customer_uuids()):
            customer = uow.customer_repository.find_one(
                uuid=customer_uuid,
                is_deleted=False
            )
            if not customer:
                raise BadRequestError(f"Customer not found with uuid: {customer_uuid}")

            depends_on = [self.get_trip_operator_task_execution_name()] if not created_task_names else [created_task_names[-1]]
            task_create, _ = create_trip_stop_with_task(
                uow=uow,
                workflow_execution=task_exe.workflow_execution,
                customer=customer,
                created_by_uuid=payload.completed_by_uuid,
                index=i,
                depends_on=depends_on,
                parent_task_execution_uuid=self.get_trip_operator_task_execution_uuid(),
                origin=TripStopOrigin.ROUTE,
            )
            created_task_names.append(task_create.name)

        # explicit finish-trip step: snapshots end inventory + completes the trip.
        # It unblocks after the last routed stop (or right after the trip task in
        # manual mode) and keeps the workflow open while ad-hoc stops are added.
        finish_depends_on = [created_task_names[-1]] if created_task_names else [self.get_trip_operator_task_execution_name()]
        create_finish_trip_task(
            uow=uow,
            workflow_execution=task_exe.workflow_execution,
            created_by_uuid=payload.completed_by_uuid,
            depends_on=finish_depends_on,
            parent_task_execution_uuid=self.get_trip_operator_task_execution_uuid(),
        )

        task_exe.result = operator_schema.model_dump(mode="json")
        task_exe.status = WorkflowStatus.COMPLETED.value
        task_exe.end_time = datetime.now()
        task_exe.completed_by_uuid = payload.completed_by_uuid
        uow.task_execution_repository.save(task_exe, commit=False)

    def validate(self):
        raise NotImplementedError("The validate method must be implemented by subclasses.")

    @property
    def name(self) -> str:
        # name of class
        return self.__class__.__name__


    def resolved_strategy(self) -> str:
        # strategy-aware, with the legacy manual_stops fallback for executions
        # started under the old form — see trip_setup.resolve_strategy
        from app.domains.task_execution.workflow_operators.trip_setup import (
            resolve_strategy,
        )

        for task_exe in self.all_tasks_executions:
            if task_exe.operator == OperatorType.START_TRIP_OPERATOR.value:
                return resolve_strategy(task_exe.result)
        return resolve_strategy(None)

    def get_service_areas(self) -> list:
        """
        This method is a placeholder for retrieving the service area names.
        It should be implemented to return the actual service area UUID.
        """
        for task_exe in self.all_tasks_executions:
            if task_exe.operator == OperatorType.START_TRIP_OPERATOR.value:
                return task_exe.result.get("service_areas")
    def get_trip_name(self) -> str:
        """The trip_name stored in the setup result — since the 2026-08 revamp
        that is the derived '<assignee>-<dd-mm-yyyy>' stamped by
        StartTripOperator (trip_name_for), on older executions whatever the
        dispatcher typed — or the start date when neither is there.

        Defaulted here rather than on either client so both agree, and so a trip
        created by an API caller that never saw the form still gets a label. The
        date is Damascus local (UTC+3): the servers run UTC and the business does
        not, so `utcnow()` would name a trip started after 21:00 with yesterday's
        date. ISO order, which sorts correctly and reads the same in both UIs.
        """
        for task_exe in self.all_tasks_executions:
            if task_exe.operator == OperatorType.START_TRIP_OPERATOR.value:
                typed = (task_exe.result or {}).get("trip_name")
                if typed and str(typed).strip():
                    return str(typed).strip()[:120]
                break
        return (datetime.utcnow() + timedelta(hours=3)).strftime("%Y-%m-%d")

    def get_vehicle_plate(self) -> str:
        """
        This method is a placeholder for retrieving the service area UUID.
        It should be implemented to return the actual service area UUID.
        """
        for task_exe in self.all_tasks_executions:
            if task_exe.operator == OperatorType.START_TRIP_OPERATOR.value:
                return task_exe.result.get("vehicle_plate")

    def get_start_warehouse_name(self) -> str:
        """
        This method is a placeholder for retrieving the service area UUID.
        It should be implemented to return the actual service area UUID.
        """
        for task_exe in self.all_tasks_executions:
            if task_exe.operator == OperatorType.START_TRIP_OPERATOR.value:
                return task_exe.result.get("start_warehouse_name")

    def get_end_warehouse_name(self) -> str:
        """
        This method is a placeholder for retrieving the service area UUID.
        It should be implemented to return the actual service area UUID.
        """
        for task_exe in self.all_tasks_executions:
            if task_exe.operator == OperatorType.START_TRIP_OPERATOR.value:
                return task_exe.result.get("end_warehouse_name")

    # def get_trip_data(self) -> TripData:
    #     """
    #     This method is a placeholder for retrieving the trip data.
    #     It should be implemented to return the actual trip data.
    #     """
    #     for task_exe in self.all_tasks_executions:
    #         if task_exe.operator_name == OperatorType.TRIP_ADD_INVENTORY_OPERATOR.value:
    #             inventory_input_list = task_exe.result.get("inventory")
    #             trip_data = TripData(
    #                 input_inventory=[
    #                     InventoryInput(
    #                         inventory_uuid=item.get("inventory_uuid"),
    #                         quantity=item.get("quantity"),
    #                         material_name=item.get("material_name"),
    #                         lot_id=item.get("lot_id")
    #                     ) for item in inventory_input_list
    #                 ]
    #
    #             )
    #             return trip_data


    def get_customer_uuids(self) -> list[str]:
        """
        This method is a placeholder for retrieving the customer UUIDs.
        It should be implemented to return the actual customer UUIDs.
        """
        for task_exe in self.all_tasks_executions:
            if task_exe.operator == OperatorType.TRIP_ROUTE_OPERATOR.value:
                return task_exe.result.get("customer_uuids", [])


    def get_trip_operator_task_execution_uuid(self):
        for task_exe in self.all_tasks_executions:
            if task_exe.operator == OperatorType.TRIP_OPERATOR.value:
                return task_exe.uuid

    def get_trip_operator_task_execution_name(self):
        for task_exe in self.all_tasks_executions:
            if task_exe.operator == OperatorType.TRIP_OPERATOR.value:
                return task_exe.name

    def get_trip_operator_task_uuid(self):
        for task_exe in self.all_tasks_executions:
            if task_exe.operator == OperatorType.TRIP_OPERATOR.value:
                return task_exe.task.uuid


