import { clsx, type ClassValue } from "clsx"
import { twMerge } from "tailwind-merge"
import { decimal, locale, t } from "./i18n.ts";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

export function formatBytes(bytes: number) {
  if (bytes >= 1024 ** 3) return `${decimal(bytes / 1024 ** 3)} GB`
  return `${Math.round(bytes / 1024 ** 2)} MB`
}

/** How long something took, in its two largest units: "45m", "3h 42m", "12d 5h". */
export function formatDuration(seconds: number) {
  const minutes = Math.floor(seconds / 60)
  if (minutes < 1) return t("Under 1m")
  if (minutes < 60) return `${minutes}m`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours}h ${minutes % 60}m`
  return `${Math.floor(hours / 24).toLocaleString(locale())}d ${hours % 24}h`
}

/** A day and time, with the year if it isn't this one. */
export function lastRan(seconds: number) {
  const date = new Date(seconds * 1000)
  const year = date.getFullYear() === new Date().getFullYear() ? undefined : "numeric"
  return date.toLocaleString(locale(), { year, month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })
}

const UUID = /^[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}$/i

// Player names come from user input and server files, so they're encoded before going into a URL
export function playerAvatarUrl(identifier: string, size = 32) {
  // crafthead.net answers 404 for anything too long to be a player name, unless it's a UUID
  const player = identifier && (identifier.length <= 16 || UUID.test(identifier)) ? identifier : "steve"
  return `https://crafthead.net/avatar/${encodeURIComponent(player)}/${size}`
}

/** Second avatar source, for when crafthead.net doesn't answer. */
export function fallbackAvatarUrl(name: string, size = 32) {
  // minotar.net answers 404 for anything but a Java username, such as a Bedrock gamertag
  const player = /^\w{1,16}$/.test(name) ? name : "steve"
  return `https://minotar.net/avatar/${player}/${size}`
}

/** For an avatar <img>'s onError. Tries the second source once, so both being down doesn't loop. */
export function showFallbackAvatar(img: HTMLImageElement, name: string, size = 32) {
  const url = fallbackAvatarUrl(name, size)
  if (img.src !== url) img.src = url
}
