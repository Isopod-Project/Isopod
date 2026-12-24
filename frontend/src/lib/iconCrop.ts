// Cutting a picture to a square before it's uploaded as a server icon (#65). The backend makes it 64x64.

const MAX_SIDE = 512;
/** Uploaded as they are: square, and small enough that the backend takes them. */
const PLAIN_SIDE = 1024;

export interface Crop { zoom: number; x: number; y: number } // x and y from 0 (left, top) to 1 (right, bottom)
export const CENTRED: Crop = { zoom: 1, x: 0.5, y: 0.5 };

/** null if the browser can't read the picture. Some it can't, the backend can. */
export async function loadPicture(file: File): Promise<HTMLImageElement | null> {
   const picture = new Image();
   const url = URL.createObjectURL(file);
   try {
      picture.src = url;
      await picture.decode();
      return picture.naturalWidth && picture.naturalHeight ? picture : null;
   } catch {
      return null;
   } finally {
      URL.revokeObjectURL(url);
   }
}

export const needsNoCrop = (picture: HTMLImageElement) => picture.naturalWidth === picture.naturalHeight && picture.naturalWidth <= PLAIN_SIDE;

/** The square of the picture that a crop keeps, in its own pixels. */
export function cropSquare(width: number, height: number, { zoom, x, y }: Crop) {
   const side = Math.min(width, height) / zoom;
   return { side, left: (width - side) * x, top: (height - side) * y };
}

export function drawCrop(canvas: HTMLCanvasElement, picture: HTMLImageElement, crop: Crop) {
   const { side, left, top } = cropSquare(picture.naturalWidth, picture.naturalHeight, crop);
   const context = canvas.getContext("2d");
   if (!context) return;
   context.clearRect(0, 0, canvas.width, canvas.height);
   context.imageSmoothingEnabled = side > canvas.width; // Pixel art stays sharp when it's enlarged
   context.imageSmoothingQuality = "high";
   context.drawImage(picture, left, top, side, side, 0, 0, canvas.width, canvas.height);
}

export async function cropToFile(picture: HTMLImageElement, crop: Crop): Promise<File | null> {
   const canvas = document.createElement("canvas");
   const { side } = cropSquare(picture.naturalWidth, picture.naturalHeight, crop);
   canvas.width = canvas.height = Math.max(64, Math.min(MAX_SIDE, Math.round(side)));
   drawCrop(canvas, picture, crop);
   const blob = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, "image/png"));
   return blob && new File([blob], "icon.png", { type: "image/png" });
}
