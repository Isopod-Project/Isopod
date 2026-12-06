import type { ServerPropertyField } from "../lib/serverProperties";

const baseInputClass = "w-full bg-[#0F0F0F] border p-3 rounded-xl focus:outline-none text-sm text-neutral-200 transition-all";
const inputClass = `${baseInputClass} border-[#333] focus:border-[#3E8ED0] hover:border-[#444]`;
const invalidInputClass = `${baseInputClass} border-red-500/70 focus:border-red-500`;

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
}

/** Names the settings blocking a save, next to the disabled button. */
export function ServerPropertyErrorSummary({ errors, className = "" }: { errors: Record<string, string>; className?: string }) {
   const messages = Object.values(errors);
   if (!messages.length) return null;
   return (
      <div role="alert" className={`text-[11px] font-medium text-red-400 space-y-1 ${className}`}>
         {messages.map(message => <p key={message}>{message}</p>)}
      </div>
   );
}

export function ServerPropertiesForm({ fields, values, onChange, errors = {}, current = {}, allowBlank = false, exclude = [] }: Props) {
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
                  <label htmlFor={id} className="text-[10px] font-bold text-neutral-500 uppercase tracking-widest pl-1">{field.label}</label>
                  {field.type === "boolean" || field.type === "select" ? (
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
                  {error && <p id={`${id}-error`} className="text-[11px] font-medium text-red-400 pl-1">{error}</p>}
                  {field.help && <p className="text-[10px] text-neutral-600 pl-1">{field.help}</p>}
               </div>
            );
         })}
      </div>
   );
}
