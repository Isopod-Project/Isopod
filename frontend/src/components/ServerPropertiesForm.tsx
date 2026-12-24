import type { ServerPropertyField } from "../lib/serverProperties";
import { MotdEditor, type MotdContext } from "./MotdEditor";

const baseInputClass = "w-full bg-sunken border p-3 rounded-xl focus:outline-none text-sm text-body transition-all";
const inputClass = `${baseInputClass} border-line focus:border-accent-line hover:border-line-strong`;
const invalidInputClass = `${baseInputClass} border-danger/70 focus:border-danger`;

const titleCase = (value: string) => value.charAt(0).toUpperCase() + value.slice(1);

interface Props {
   fields: ServerPropertyField[];
   /** Env var -> value set for this server. */
   values: Record<string, string>;
   onChange: (env: string, value: string) => void;
   /** Env var -> why its value can't be saved. */
   errors?: Record<string, string>;
   /** Env var -> value server.properties has now, shown for settings that aren't set. */
   current?: Record<string, string>;
   /** Create forms: a blank value means "Minecraft's default" and is left out. */
   allowBlank?: boolean;
   exclude?: string[];
   /** Shows the MOTD with formatting buttons and a preview. */
   motd?: MotdContext;
}

/** Names the settings blocking a save, next to the disabled button. */
export function ServerPropertyErrorSummary({ errors, className = "" }: { errors: Record<string, string>; className?: string }) {
   const messages = Object.values(errors);
   if (!messages.length) return null;
   return (
      <div role="alert" className={`text-[11px] font-medium text-danger space-y-1 ${className}`}>
         {messages.map(message => <p key={message}>{message}</p>)}
      </div>
   );
}

export function ServerPropertiesForm({ fields, values, onChange, errors = {}, current = {}, allowBlank = false, exclude = [], motd }: Props) {
   const shown = fields.filter(f => !exclude.includes(f.env));
   return (
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-5">
         {shown.map(field => {
            const set = values[field.env];
            const value = set ?? (allowBlank ? "" : (current[field.env] ?? field.default));
            const id = `server-property-${field.env}`;
            const error = errors[field.env];
            const choices = field.type === "boolean" ? ["true", "false"] : field.options || [];
            return (
               <div key={field.env} className={`space-y-2 ${field.type === "text" ? "sm:col-span-2" : ""}`}>
                  <label htmlFor={id} className="text-[11px] font-bold text-faint uppercase tracking-widest pl-1">{field.label}</label>
                  {field.env === "MOTD" && motd ? (
                     <MotdEditor
                        id={id}
                        value={value}
                        placeholder={allowBlank ? motd.placeholder ?? `Default: ${motd.defaultText ?? field.default}` : undefined}
                        error={error}
                        context={{ ...motd, maxPlayers: values.MAX_PLAYERS || current.MAX_PLAYERS }}
                        onChange={next => onChange(field.env, next)}
                        className={error ? invalidInputClass : inputClass}
                     />
                  ) : field.type === "boolean" || field.type === "select" ? (
                     <select id={id} value={value.toLowerCase()} onChange={e => onChange(field.env, e.target.value)} className={`${inputClass} appearance-none`}>
                        {allowBlank && <option value="">Default ({field.type === "boolean" ? (field.default === "true" ? "On" : "Off") : titleCase(field.default)})</option>}
                        {choices.map(choice => (
                           <option key={choice} value={choice}>
                              {field.type === "boolean" ? (choice === "true" ? "On" : "Off") : titleCase(choice)}
                           </option>
                        ))}
                     </select>
                  ) : (
                     <input
                        id={id}
                        // Not type="number": that reports half-typed input like "5-" as blank, which would pass as unset
                        type="text"
                        inputMode={field.type === "number" ? "numeric" : undefined}
                        value={value}
                        placeholder={allowBlank ? `Default: ${field.default}` : undefined}
                        onChange={e => onChange(field.env, e.target.value)}
                        aria-invalid={error ? true : undefined}
                        aria-describedby={error ? `${id}-error` : undefined}
                        className={error ? invalidInputClass : inputClass}
                     />
                  )}
                  {error && <p id={`${id}-error`} className="text-[11px] font-medium text-danger pl-1">{error}</p>}
                  {field.help && <p className="text-[11px] text-faint pl-1">{field.help}</p>}
               </div>
            );
         })}
      </div>
   );
}
