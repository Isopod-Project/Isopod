import type { ServerPropertyField } from "../lib/serverProperties";

const inputClass = "w-full bg-[#0F0F0F] border border-[#333] p-3 rounded-xl focus:outline-none focus:border-[#3E8ED0] text-sm text-neutral-200 transition-all hover:border-[#444]";

const titleCase = (value: string) => value.charAt(0).toUpperCase() + value.slice(1);

interface Props {
   fields: ServerPropertyField[];
   /** Env var -> value set for this server. */
   values: Record<string, string>;
   onChange: (env: string, value: string) => void;
   /** Env var -> value server.properties has now, shown for settings that aren't set. */
   current?: Record<string, string>;
   /** Create forms: a blank value means "Minecraft's default" and is left out. */
   allowBlank?: boolean;
   exclude?: string[];
}

export function ServerPropertiesForm({ fields, values, onChange, current = {}, allowBlank = false, exclude = [] }: Props) {
   const shown = fields.filter(f => !exclude.includes(f.env));
   return (
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-5">
         {shown.map(field => {
            const set = values[field.env];
            const value = set ?? (allowBlank ? "" : (current[field.env] ?? field.default));
            const id = `server-property-${field.env}`;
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
                        type={field.type === "number" ? "number" : "text"}
                        min={field.min ?? undefined}
                        max={field.max ?? undefined}
                        value={value}
                        placeholder={allowBlank ? `Default: ${field.default}` : undefined}
                        onChange={e => onChange(field.env, e.target.value)}
                        className={inputClass}
                     />
                  )}
                  {field.help && <p className="text-[10px] text-neutral-600 pl-1">{field.help}</p>}
               </div>
            );
         })}
      </div>
   );
}
