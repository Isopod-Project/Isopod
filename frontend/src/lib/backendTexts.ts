import { msg, t, type Msg } from "./i18n.ts";

// What Isopod's backend says in English and the dashboard shows as part of itself (#189): statuses, the fields of
// Server Settings, and reasons. Error messages stay in English, as does whatever isn't here.
// tests/i18n.test.mjs compares this with the backend's code.

/** They're found by their English text, so this only has them translated. */
export const BACKEND_TEXTS: Msg[] = [
   // Statuses (get_instance_status in main.py, and what an operation is doing)
   msg("Offline"), msg("Online"), msg("Sleeping"), msg("Unknown"),
   msg("Starting..."), msg("Stopping..."), msg("Restarting..."), msg("Restarting after crash..."),
   msg("Out of memory"), msg("Failed to start"), msg("Crash loop stopped"),
   msg("Building Spigot (takes a few minutes)..."), msg("Preparing level..."), msg("Loading mods..."),
   msg("Loading properties..."), msg("Starting Minecraft server..."), msg("Downloading server files..."),
   msg("Downloading server image..."), msg("Backing up the world..."), msg("Finding server pack..."),
   msg("Server pack..."), msg("Unpacking server pack..."),
   // server_properties.py
   msg("MOTD"), msg("The message shown under the server in the multiplayer list."),
   msg("Server name"), msg("The name shown in the server list."),
   msg("Max players"), msg("How many players can be online at once."),
   msg("View distance"), msg("How many chunks around each player the server sends."),
   msg("Simulation distance"), msg("Tick distance"), msg("How many chunks around each player keep ticking."),
   msg("Difficulty"), msg("Peaceful"), msg("Easy"), msg("Normal"), msg("Hard"),
   msg("Game mode"), msg("The game mode new players start in."), msg("Survival"), msg("Creative"), msg("Adventure"), msg("Spectator"),
   msg("PvP"), msg("Players can hurt each other."),
   msg("Online mode"), msg("Check players against Mojang's account servers. Turn off only for offline LAN play."),
   msg("Players must sign in with an Xbox account."),
   msg("Allow flight"), msg("Don't kick players who fly in survival, e.g. with a flight mod."),
   msg("Hardcore"), msg("Players are set to spectator when they die."),
   msg("Spawn protection"), msg("Radius around spawn that only operators can build in. 0 turns it off."),
   msg("Allow Nether"), msg("Players can travel to the Nether."),
   msg("Command blocks"), msg("Command blocks run their commands."),
   msg("Force game mode"), msg("Put players in the default game mode every time they join."),
   msg("Spawn monsters"), msg("Hostile mobs spawn."),
   msg("Allow cheats"), msg("Commands like /give work."),
   msg("Player idle timeout"), msg("Minutes before an idle player is kicked. 0 never kicks."),
   // Why a snapshot was taken
   msg("Before an update"), msg("Before rolling back"), msg("Before changing mods"), msg("Before changing plugins"),
   msg("Before changing datapacks"), msg("Before changing add-ons"), msg("Before updating mods"), msg("Before updating plugins"),
   msg("Minecraft version"), msg("server type"), msg("CurseForge settings"), msg("mods"), msg("plugins"),
   msg("The Nether"), msg("The End"),
   // server_packs.py
   msg("This pack has no server pack."),
   msg("The author only allows downloading this pack's server pack with the CurseForge app."),
   msg("This pack's server pack doesn't contain its mods."),
   msg("This pack's server pack only contains some of its mods."),
   msg("This pack's server pack can't be read."),
   msg("Isopod couldn't check this pack's server pack."),
   msg("This version's server pack is made differently from the one before."),
   msg("This pack's server pack couldn't be installed."),
   msg("CurseForge no longer has some mods of this pack's server pack."),
   msg("This pack's server pack couldn't be downloaded."),
   // Sentences. What the backend puts together from several is translated one by one.
   msg("Unknown device"),
   msg("Modrinth doesn't have this file, so Isopod can't tell what it is."),
   msg("It's part of the modpack, which decides its version."),
   msg("Another file of it is installed too."),
   msg("Remove one of them first."),
   msg("Its new version has several files, and Isopod can't tell which one you need."),
   msg("Permissions saved. They will apply the next time the server starts."),
   msg("Permissions saved. Restart the server to apply all changes."),
   msg("Permissions saved and applied to the running server."),
   msg("Running."),
   msg("It ran out of memory."),
   msg("It's being started again."),
   msg("It was started again, and is running now."),
   msg("It stopped because Isopod restarted, and its Restart automatically setting didn't start it again."),
   msg("Usually that's an error while starting."),
   msg("Its log or crash report says more."),
   msg("It was killed from outside, often because the computer ran out of memory."),
   msg("Java or a native library crashed."),
   msg("Something outside Isopod told it to stop."),
   msg("It's stopped, and its container was removed."),
   msg("That's what stopping it from Isopod does."),
   msg("It has never been started."),
   msg("Its container was made, but never ran."),
   msg("Docker is removing its container."),
   msg("Docker couldn't remove its container completely."),
   msg("Restarting Docker or the computer usually helps."),
   msg("It stopped, and is being started again."),
   msg("It was killed from Isopod."),
   msg("It shut down normally, for example with the stop command."),
   msg("Free up some space before worlds stop saving: delete old backups, or remove servers under Settings → Deleted Servers."),
   msg("New backups may fail until you delete old ones."),
   msg("Reduce RAM allocations or run fewer servers at once."),
   msg("It was installed when the snapshot was taken but isn't any more."),
   msg("Isopod couldn't match this suspect to an installed mod file."),
   msg("No snapshot was taken before the crash, so Isopod has no earlier version of this mod on record and won't guess one."),
   msg("It was installed after the snapshot, so there's no earlier version to go back to."),
   msg("Disable it in the Mods tab to test whether it causes the crash."),
   msg("It hasn't changed since the oldest snapshot, so rolling it back won't help."),
   msg("The crash may come from another change or from how it works with another mod."),
];

/** Those with something in them. A group called `what` is one or more of the texts above. */
export const PATTERNS: [RegExp, Msg][] = [
   [/^Preparing spawn area \((?<percent>\d+)%\)$/, msg("Preparing spawn area ({percent}%)")],
   [/^Server pack: (?<percent>\d+)%$/, msg("Server pack: {percent}%")],
   [/^Before changing (?<what>Minecraft version|server type) (?<from>.+) → (?<to>.+)$/, msg("Before changing {what} {from} → {to}")],
   [/^Before switching the modpack to (?<version>.+)$/, msg("Before switching the modpack to {version}")],
   [/^Before resetting (?<what>The Nether|The End) of (?<world>.+)$/, msg("Before resetting {what} of {world}")],
   [/^Before changing (?<what>.+)$/, msg("Before changing {what}")],
   [/^(?<browser>Edge|Opera|Samsung Internet|Firefox|Chrome|Safari) on (?<system>.+)$/, msg("{browser} on {system}")],
   [/^It failed to start, with exit code (?<code>-?\d+)\.$/, msg("It failed to start, with exit code {code}.")],
   [/^It stopped unexpectedly with exit code (?<code>-?\d+|\?)\.$/, msg("It stopped unexpectedly with exit code {code}.")],
   [/^That happened (?<count>\d+) times in a row, so Isopod stopped restarting it\.$/, msg("That happened {count} times in a row, so Isopod stopped restarting it.")],
   [/^That happened (?<count>\d+) times within 2 minutes, so Isopod stopped restarting it\.$/, msg("That happened {count} times within 2 minutes, so Isopod stopped restarting it.")],
   [/^The disk with your servers is almost full: (?<free>[\d.]+ [GM]B) of (?<total>[\d.]+ [GM]B) is free\.$/, msg("The disk with your servers is almost full: {free} of {total} is free.")],
   [/^The disk with your backups is almost full: (?<free>[\d.]+ [GM]B) of (?<total>[\d.]+ [GM]B) is free\.$/, msg("The disk with your backups is almost full: {free} of {total} is free.")],
   [/^Server memory limits add up to (?<size>[\d.]+) GiB\.$/, msg("Server memory limits add up to {size} GiB.")],
   [/^The host has (?<size>[\d.]+) GiB, including 1 GiB reserved for Isopod and the OS\.$/, msg("The host has {size} GiB, including 1 GiB reserved for Isopod and the OS.")],
   [/^Named as a suspect in the crash report, and it changed from (?<from>.+) to (?<to>.+) after this snapshot was taken\.$/, msg("Named as a suspect in the crash report, and it changed from {from} to {to} after this snapshot was taken.")],
];

/** A text from the backend in the user's language, or as it is if part of it has no translation. */
export const fromBackend = (text: string | null | undefined): string => {
   if (!text) return "";
   const whole = translate(text);
   if (whole !== text) return whole;
   const sentences = text.split(/(?<=\.) (?=[A-Z])/);
   const translated = sentences.map(translate);
   return translated.some((sentence, i) => sentence === sentences[i]) ? text : translated.join(" ");
};

const translate = (text: string): string => {
   const translated = t(text);
   if (translated !== text) return translated;
   for (const [pattern, sentence] of PATTERNS) {
      const groups = pattern.exec(text)?.groups;
      if (groups) return t(sentence, "what" in groups ? { ...groups, what: groups.what.split(", ").map(what => t(what)).join(", ") } : groups);
   }
   return text;
};

/** For inside a sentence: "Before an update" becomes "before an update". */
export const midSentence = (text: string) => text.charAt(0).toLowerCase() + text.slice(1);
