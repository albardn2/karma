import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useLanguage } from "@/contexts/LanguageContext";

/**
 * The employee's attendance card. A USB RFID reader types the code and then
 * Enter, so Enter is swallowed here: it means "card read", not "submit the form".
 */
export function RfidCodeInput({
  value,
  onChange,
}: {
  value: string | null | undefined;
  onChange: (value: string) => void;
}) {
  const { t } = useLanguage();
  return (
    <div className="space-y-2">
      <Label htmlFor="rfid_code">{t("employees.rfidCode")}</Label>
      <Input
        id="rfid_code"
        value={value || ""}
        autoComplete="off"
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") e.preventDefault();
        }}
        placeholder={t("employees.rfidCodePlaceholder")}
      />
      <p className="text-xs text-muted-foreground">{t("employees.rfidCodeHelp")}</p>
    </div>
  );
}
