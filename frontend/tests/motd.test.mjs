import test from "node:test";
import assert from "node:assert/strict";
import { hasHexColours, motdText, motdValue, parseMotd, restyle } from "../src/lib/motd.ts";

const shown = (text, hex) => parseMotd(text, hex).map((c) => [c.text, c.style]);

test("codes are read like the game does", () => {
   assert.deepEqual(shown("§6a§lb§rc"), [["a", { colour: "6" }], ["b", { colour: "6", bold: true }], ["c", {}]]);
   // A colour ends formats, capitals work, unknown codes vanish, and a lone § at the end is text
   assert.deepEqual(shown("§l§Ab§zc§"), [["b", { colour: "a" }], ["c", { colour: "a" }], ["§", { colour: "a" }]]);
});

test("hex colours are one colour where the server knows them, and else the last digit's", () => {
   const text = "§x§f§f§0§0§a§aHi";
   assert.deepEqual(shown(text)[0], ["H", { colour: "#FF00AA" }]);
   assert.deepEqual(shown(text, false)[0], ["H", { colour: "a" }]);
   assert.deepEqual(shown("§x§f§fHi")[0], ["H", { colour: "f" }]);
});

test("picking a look changes only the selected text, and the selection stays on it", () => {
   const red = restyle("one two three", 4, 7, { colour: "c" });
   assert.equal(red.text, "one §ctwo§r three");
   assert.equal(red.text.slice(red.start, red.end), "two");
   const bold = restyle(red.text, red.start, red.end, { format: "bold" });
   assert.equal(bold.text, "one §c§ltwo§r three");
   const hex = restyle(bold.text, bold.start, bold.end, { colour: "#12ABEF" });
   assert.equal(hex.text, "one §x§1§2§a§b§e§f§ltwo§r three");
   assert.equal(restyle(hex.text, hex.start, hex.end, { format: "bold" }).text, "one §x§1§2§a§b§e§ftwo§r three");
   assert.equal(restyle(hex.text, 0, hex.text.length, "clear").text, "one two three");
});

test("a format goes on all of a mixed selection first, and codes alone can't be styled", () => {
   assert.equal(restyle("a§lb", 0, 4, { format: "bold" }).text, "§lab");
   assert.deepEqual(restyle("§6a", 0, 2, { format: "bold" }), { text: "§6a", start: 0, end: 2 });
   assert.equal(restyle("a\n😀b", 2, 4, { colour: "e" }).text, "a\n§e😀§rb");
});

test("restyling keeps what the rest looks like", () => {
   for (const text of ["§6Gold §lbold§r §x§f§f§0§0§a§ahex§r plain\n§osecond", "§k§n§mall§r x", "§a§b§cx§r§ry"]) {
      const chars = parseMotd(text);
      const next = restyle(text, chars[0].at, chars[0].at + 1, { colour: "4" });
      assert.deepEqual(shown(next.text).slice(1), shown(text).slice(1), text);
      assert.equal(shown(next.text)[0][1].colour, "4");
   }
});

test("codes outside the selection stay as they are written, also ones the game ignores", () => {
   assert.equal(restyle("A §zcustom§a", 0, 1, { format: "bold" }).text, "§lA§r §zcustom§a");
   assert.equal(restyle("A §😀!", 0, 1, { format: "bold" }).text, "§lA§r §😀!");
   assert.equal(restyle("§L§6§6Gold§Z x", 13, 14, { colour: "c" }).text.startsWith("§L§6§6Gold§Z"), true);
   assert.equal(restyle("a§zb", 0, 4, { colour: "c" }).text, "§ca§zb");
   // At the end they're for what's typed next, unless they were selected to be cleared
   assert.equal(restyle("§6Hi§a", 2, 4, { format: "bold" }).text, "§6§lHi§a");
   assert.equal(restyle("Hi§zyou§l", 0, 9, "clear").text, "Hiyou");
   assert.equal(shown("§😀!")[0][0], "!");
});

test("the second line is a typed-out \\n in the variable, and a third becomes a space", () => {
   assert.equal(motdValue("one\ntwo"), "one\\ntwo");
   assert.equal(motdValue("one\r\ntwo\nthree"), "one\\ntwo three");
   assert.equal(motdValue("one\\ntwo\\nthree"), "one\\ntwo three");
   // More lines that were saved before stay, but no more come in
   assert.equal(motdValue("one\ntwo\nthree!", "one\\ntwo\\nthree"), "one\\ntwo\\nthree!");
   assert.equal(motdValue("a\nb\nc\nd", "a\\nb\\nc"), "a\\nb\\nc d");
   assert.equal(motdText("one\\ntwo"), "one\ntwo");
   assert.equal(motdText(motdValue("a\n")), "a\n");
});

test("only Paper and its forks from 1.16 on know hex colours", () => {
   for (const [type, version, expected] of [["PAPER", "latest", true], ["purpur", "1.16.5", true], ["FOLIA", "26.3", true], ["SPIGOT", "1.21.11", true],
      ["PAPER", "1.15.2", false], ["PAPER", "1.8", false], ["VANILLA", "latest", false], ["FABRIC", "1.21", false], [undefined, undefined, false]])
      assert.equal(hasHexColours(type, version), expected, `${type} ${version}`);
});
