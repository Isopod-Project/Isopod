import { useEffect, useRef, useState } from "react";
import { Image as ImageIcon } from "lucide-react";
import { DialogPanel } from "./DialogPanel";
import { CENTRED, cropSquare, cropToFile, drawCrop } from "../lib/iconCrop";
import { t } from "../lib/i18n";

interface Props {
   picture: HTMLImageElement;
   /** The square picture, or null if it was called off. */
   onDone: (file: File | null) => void;
}

const VIEW = 256;
const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));

/** Lets the user pick the square part of a picture that becomes a server's icon. */
export function IconCropper({ picture, onDone }: Props) {
   const [crop, setCrop] = useState(CENTRED);
   const [failed, setFailed] = useState(false);
   const canvasRef = useRef<HTMLCanvasElement>(null);
   const dragging = useRef<{ x: number; y: number } | null>(null);
   const { naturalWidth: width, naturalHeight: height } = picture;
   const { side } = cropSquare(width, height, crop);

   useEffect(() => { if (canvasRef.current) drawCrop(canvasRef.current, picture, crop); }, [picture, crop]);

   const drag = (e: React.PointerEvent<HTMLCanvasElement>) => {
      const from = dragging.current;
      if (!from) return;
      dragging.current = { x: e.clientX, y: e.clientY };
      // One pixel on screen is this many of the picture, however large the canvas is shown
      const scale = side / e.currentTarget.getBoundingClientRect().width;
      setCrop(c => ({
         ...c,
         x: width > side ? clamp(c.x - (e.clientX - from.x) * scale / (width - side), 0, 1) : c.x,
         y: height > side ? clamp(c.y - (e.clientY - from.y) * scale / (height - side), 0, 1) : c.y,
      }));
   };
   const use = async () => {
      const file = await cropToFile(picture, crop);
      if (file) onDone(file);
      else setFailed(true);
   };

   const slider = (label: string, key: "zoom" | "x" | "y", min: number, max: number, movable: boolean) => (
      <label className="flex items-center gap-3 text-xs text-muted">
         <span className="w-20 shrink-0">{label}</span>
         <input type="range" min={min} max={max} step={0.01} value={crop[key]} disabled={!movable}
            onChange={(e) => setCrop(c => ({ ...c, [key]: Number(e.target.value) }))}
            className="flex-1 min-w-0 accent-accent-line disabled:opacity-40" />
      </label>
   );

   return (
      <div className="fixed inset-0 z-[1000] flex items-center justify-center bg-overlay p-4 animate-in fade-in duration-200">
         <DialogPanel labelledBy="icon-crop-title" onEscape={() => onDone(null)} className="bg-raised border border-line rounded-lg shadow-2xl w-full max-w-sm max-h-full overflow-y-auto">
            <h3 id="icon-crop-title" className="px-6 py-4 border-b border-line bg-surface font-bold text-strong flex items-center gap-2">
               <ImageIcon className="w-4 h-4 text-accent-text shrink-0" /> {t("Crop icon")}
            </h3>
            <div className="p-6 space-y-4">
               <p className="text-xs text-muted">{t("Minecraft shows a square icon of 64×64 pixels. Drag the picture or use the sliders.")}</p>
               <canvas
                  ref={canvasRef}
                  width={VIEW}
                  height={VIEW}
                  role="img"
                  aria-label={t("What the icon will show")}
                  onPointerDown={(e) => { dragging.current = { x: e.clientX, y: e.clientY }; e.currentTarget.setPointerCapture(e.pointerId); }}
                  onPointerMove={drag}
                  onPointerUp={() => { dragging.current = null; }}
                  onPointerCancel={() => { dragging.current = null; }}
                  className="block mx-auto w-64 max-w-full aspect-square bg-sunken border border-line rounded cursor-move touch-none"
               />
               {slider(t("Zoom"), "zoom", 1, 8, true)}
               {slider(t("Left to right"), "x", 0, 1, width > side)}
               {slider(t("Top to bottom"), "y", 0, 1, height > side)}
               {failed && <p role="alert" className="text-xs text-danger">{t("Couldn't cut this picture. Try another one.")}</p>}
            </div>
            <div className="px-6 py-4 bg-surface border-t border-line flex justify-end gap-2">
               <button type="button" onClick={() => onDone(null)} className="px-4 py-2 rounded bg-control hover:bg-hover-strong text-soft text-sm font-medium transition-colors">{t("Cancel")}</button>
               <button type="button" onClick={() => void use()} className="px-4 py-2 rounded bg-accent hover:bg-accent-hover text-on-solid text-sm font-bold transition-colors">{t("Use Icon")}</button>
            </div>
         </DialogPanel>
      </div>
   );
}
