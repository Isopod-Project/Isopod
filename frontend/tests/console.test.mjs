import test from "node:test";
import assert from "node:assert/strict";
import { simplifyConsole } from "../src/lib/console.ts";

const simplify = (lines) => simplifyConsole(lines.map(text => ({ text, fromCommand: false }))).map(l => l.text);
const AIR = "[02:07:16] [Worker-Main-3/ERROR] [minecraft/ItemStack]: Tried to load invalid item: 'Item must not be minecraft:air'";

test("Simplified hides harmless mod messages (#443)", () => {
   assert.deepEqual(simplify([
      "[01:57:55] [main/INFO] [KubeJS Server/]: Recipe silentgear:grip_blueprint[minecraft:crafting_shapeless] failed to parse due to an error on component: Invalid component ingredients: ingredient[] - Component 'ingredient' is not allowed to be empty!",
      "[01:57:55] [main/INFO] [KubeJS Server/]: Recipe silentgear:ring_template[minecraft:crafting_shaped] failed to parse due to an error on component: Invalid component key: pattern<ingredient> - Component 'ingredient' is not allowed to be empty!",
      "[01:58:18] [main/ERROR] [minecraft/AdvancementTree]: Couldn't load advancements: [dungeons_arise:find_fishing_hut]",
      "[01:58:18] [main/WARN] [ne.ne.ne.co.lo.LootModifierManager/]: Could not decode GlobalLootModifier with json id tempad:tempad_loot_modifier - error: Not a JSON object: null",
      "[01:58:18] [main/WARN] [co.ia.ju.Jupiter/]: Notice: Jupiter cannot resolve 70 empty List<Enum> since technical issue in Java, it is recommended to add a value in default value list.",
      "[01:58:18] [main/ERROR] [Curios API/]: Parsing error loading curio slot rsinsertexportupgrade:curio",
      "java.lang.IllegalArgumentException: set is not a valid operation!",
      "\tat top.theillusivec4.curios.Foo.bar(Foo.java:1) ~[curios.jar:?]",
      "[01:58:18] [main/ERROR] [Curios API/]: example is not a registered slot type!",
      "[01:58:20] [main/ERROR] [ne.ne.ne.re.DataMapLoader/]: Object with ID enderio:xpjuice specified in data map for registry minecraft:fluid doesn't exist",
      "[01:58:22] [main/WARN] [Supplementaries/]: Error white registering dispenser behavior for item justdirethings:fuel_canister: java.lang.IllegalStateException: Cannot get config value before config is loaded.",
      "[01:58:29] [Server thread/INFO] [Silent Gear/]: - Compound: 48",
      "[01:58:29] [Server thread/INFO] [potionsmaster/]: === Server Started - Registering Dynamic Recipes ===",
      "[02:00:35] [Server thread/INFO] [ne.bl.mo.ba.co.pr.ModProxyImpl/]: Mod proxy <unnamed> resolved as net.blay09.mods.balm.Foo@2ccc847d",
      AIR,
      "[01:58:18] [main/INFO] [SomeMod/]: Migrating config v1 > v2",
      "[12:00:00 INFO]: [SomePlugin] Enabling SomePlugin v1.0",
      "[02:13:53] [iron431-patreon-service/ERROR] [io.re.ir.IronsLib/]: Failed to handle Data response: java.net.http.HttpConnectTimeoutException: HTTP connect timed out",
      "[19:23:26] [Worker-Main-26/ERROR] [minecraft/Allay]: Failed to parse vibration listener for Allay: 'No key selector in MapLike[{}]'",
      "[19:24:25] [Server thread/ERROR] [no.mo.lo.co.ap.LootrAPI/]: Unable to fill loot container in minecraft:overworld at BlockPos{x=-440, y=72, z=1920} as the loot table 'ctov:village/mesa/smith' couldn't be resolved!",
   ]), []);
});

test("Simplified keeps what matters", () => {
   const kept = [
      "[01:58:22] [Server thread/INFO] [minecraft/DedicatedServer]: Starting minecraft server version 1.21.1",
      "[01:58:27] [Server thread/INFO] [minecraft/DedicatedServer]: Done (4.618s)! For help, type \"help\"",
      "[01:58:27] [Server thread/INFO] [minecraft/RconThread]: RCON running on 0.0.0.0:25575",
      "[12:00:00] [main/INFO]: Loading 45 mods:",
      "\t- fabric-api 0.100.0",
      "[01:59:33] [Server thread/INFO] [minecraft/MinecraftServer]: Alex joined the game",
      "[04:53:22] [Server thread/INFO] [minecraft/MinecraftServer]: Alex left the game",
      "[06:03:21] [User Authenticator #4/ERROR] [minecraft/ServerLoginPacketListenerImpl]: Username 'Alex' tried to join with an invalid session",
      // Chat: NeoForge, vanilla, unsigned, Paper, a chat plugin's format, Pumpkin
      "[02:00:29] [Server thread/INFO] [minecraft/MinecraftServer]: <Alex> Tried to load invalid item: lol",
      "[12:00:00] [Server thread/INFO]: <Alex> hi",
      "[12:00:00] [Server thread/INFO]: [Not Secure] <Alex> hi",
      "[12:00:00 INFO]: [VIP] <Alex> hi",
      "[12:00:00 INFO]: [VIP] Alex > hi",
      "[12:00:00] [Async Chat Thread - #0/INFO]: Alex: hi",
      "00:54:10  INFO <Alex> hi",
      "[2026-10-28 12:01:00:000 INFO] <Alex> hi",
      "[12:00:00] [Server thread/INFO]: <<VIP> Alex> hi",
      "[12:00:00 INFO]: (Admin) <Alex> hi",
      "[12:00:00 INFO]: [VIP] Alex> hi",
      // Chat quoting a whole harmless line
      `[02:00:29] [Server thread/INFO] [minecraft/MinecraftServer]: <Alex> ${AIR}`,
      "[02:00:29] [Server thread/INFO]: <Alex> [Curios API/]: Parsing error loading curio slot a:b",
      "[02:00:29] [Server thread/INFO]: <Alex> [iron431-patreon-service/ERROR] HTTP connect timed out",
      `[12:00:00] [Async Chat Thread - #0/INFO]: Alex: ${AIR}`,
      // What `say` writes
      "[12:00:00 INFO]: [Not Secure] [Rcon] hello",
      "[12:00:00] [Server thread/INFO] [minecraft/MinecraftServer]: [Not Secure] [Rcon] hello",
      "[12:00:00] [Server thread/ERROR]: Encountered an unexpected exception",
      "java.lang.NullPointerException: Ticking entity",
      "\tat foo.Exception.bar(Foo.java:1)",
   ];
   assert.deepEqual(simplify(kept), kept);
});

test("A real failure right after a harmless line still shows", () => {
   const failures = ["Exception in thread \"main\" java.lang.IllegalStateException", "[12:00:00] [main/ERROR]: Failed to start the minecraft server", "java.lang.RuntimeException: boom"];
   assert.deepEqual(simplify([AIR, ...failures]), failures);
   const crash = ["java.lang.NullPointerException: Ticking entity", "\tat foo.Exception.bar(Foo.java:1)", "Caused by: java.lang.IllegalStateException: corrupted chunk"];
   assert.deepEqual(simplify([AIR, ...crash]), crash);
});

test("Command output stays, whatever it says", () => {
   const line = { text: AIR, fromCommand: true };
   assert.deepEqual(simplifyConsole([line]), [line]);
});
