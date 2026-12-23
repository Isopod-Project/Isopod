interface SwitchProps {
   label: string;
   checked: boolean;
   onChange: (checked: boolean) => void;
   /** The background when it's on */
   color?: string;
   small?: boolean;
   disabled?: boolean;
}

export function Switch({ label, checked, onChange, color = "bg-accent", small = false, disabled = false }: SwitchProps) {
   const knob = small ? `top-0.5 ${checked ? "left-5" : "left-0.5"}` : `top-1 ${checked ? "left-7" : "left-1"}`;
   return (
      <button
         type="button"
         role="switch"
         aria-checked={checked}
         aria-label={label}
         disabled={disabled}
         onClick={() => onChange(!checked)}
         className={`${small ? "w-10 h-5" : "w-12 h-6"} rounded-full transition-all relative flex-shrink-0 disabled:opacity-40 disabled:cursor-not-allowed ${checked ? color : "bg-switch-off"}`}
      >
         <span className={`absolute w-4 h-4 bg-white rounded-full transition-all ${knob}`} />
      </button>
   );
}
