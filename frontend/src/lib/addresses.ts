import { t } from "./i18n.ts";

/** Where players connect to a server: the parts of its status and settings that say so (#333). */
export interface ServerAddressInfo {
   port?: number | string | null
   // Null: the lookup failed. Left out: it isn't done yet.
   publicIp?: string | null
   hostname?: string | null
   bedrockAddress?: string | null
   bedrockPort?: number | null
   isBedrock: boolean
   lan: string | null
}

export interface ServerAddress {
   id: "hostname" | "lan" | "public" | "bedrock"
   label: string
   // Null: unavailable. Undefined: not known yet.
   address: string | null | undefined
   hint: string
}

/** host:port, with the brackets an IPv6 address needs. */
export const withPort = (host: string, port: number | string) => host.includes(":") ? `[${host}]:${port}` : `${host}:${port}`

const LAN_IPV4 = /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/
const LAN_NAME = /^[^.]+$|\.(local|lan|home|internal|home\.arpa)$/

/** The address the dashboard was opened with, if other devices on the network can use it too. */
export function lanAddressFrom(hostname: string): string | null {
   const host = hostname.toLowerCase().replace(/^\[|\]$/g, "")
   if (host.includes(":")) return /^f[cd]/.test(host) ? host : null
   if (/^[\d.]+$/.test(host)) return LAN_IPV4.test(host) ? host : null
   return host && host !== "localhost" && LAN_NAME.test(host) ? host : null
}

export function serverAddresses({ port, publicIp, hostname, bedrockAddress, bedrockPort, isBedrock, lan }: ServerAddressInfo): ServerAddress[] {
   const at = (host: string | null | undefined, onPort: number | string) => host && withPort(host, onPort)
   const bedrockHint = t("Bedrock players join with this address and port (TCP and UDP). The Bedrock Address setting changes it.")
   // Bedrock servers tell players one address to connect to, so no other one works
   if (isBedrock) return [{ id: "bedrock", label: t("Address"), address: at(bedrockAddress, port || 19132), hint: bedrockHint }]
   const list: ServerAddress[] = [
      { id: "lan", label: "LAN", address: at(lan, port || 25565), hint: t("For players on the same network as the server") },
      { id: "public", label: t("Internet"), address: at(publicIp, port || 25565), hint: t("For players anywhere else. The port has to be forwarded on your router.") },
   ]
   if (hostname) list.unshift({ id: "hostname", label: t("Hostname"), address: hostname, hint: t("For Java players anywhere, once the hostname points to this computer") })
   if (bedrockPort) list.push({ id: "bedrock", label: "Bedrock", address: at(bedrockAddress, bedrockPort), hint: bedrockHint })
   return list
}
