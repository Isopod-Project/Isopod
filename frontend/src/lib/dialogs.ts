/** What the shared dialog and toast take. App.tsx has them; panels get them as props. */
export type AlertKind = "error" | "warning" | "info";
/** destructive: a red button, and Enter doesn't press it. For what loses something. */
export type DialogButtons = { confirmLabel?: string; cancelLabel?: string; destructive?: boolean };

export type ShowAlert = (message: string, title?: string, kind?: AlertKind) => Promise<void>;
export type ShowConfirm = (message: string, title?: string, buttons?: DialogButtons) => Promise<boolean>;
export type ShowPrompt = (message: string, defaultValue?: string, title?: string, buttons?: DialogButtons) => Promise<string | null>;
/** For what went well: says so without asking for a click. */
export type ShowToast = (message: string) => void;
