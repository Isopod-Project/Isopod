import test from "node:test";
import assert from "node:assert/strict";
import { lanAddressFrom, serverAddresses, withPort } from "../src/lib/addresses.ts";

test("IPv6 addresses get brackets in front of a port", () => {
   assert.equal(withPort("192.168.1.20", 25565), "192.168.1.20:25565");
   assert.equal(withPort("minecraft.local", 25565), "minecraft.local:25565");
   assert.equal(withPort("2001:db8::1", 25565), "[2001:db8::1]:25565");
});

test("the dashboard's address counts as the LAN address only if others on the network can use it", () => {
   for (const [host, lan] of [
      ["192.168.1.20", "192.168.1.20"], ["10.0.0.5", "10.0.0.5"], ["172.16.0.1", "172.16.0.1"], ["172.31.9.9", "172.31.9.9"],
      ["[fd12:3456::1]", "fd12:3456::1"], ["nas", "nas"], ["Isopod.local", "isopod.local"], ["box.home.arpa", "box.home.arpa"],
      ["localhost", null], ["walk-1.localhost", null], ["127.0.0.1", null], ["[::1]", null], ["[fe80::1]", null], ["", null],
      ["172.15.0.1", null], ["172.32.0.1", null], ["203.0.113.5", null], ["[2001:db8::1]", null], ["panel.example.com", null],
   ]) assert.equal(lanAddressFrom(host), lan, host);
});

const labels = (info) => serverAddresses(info).map(({ label, address }) => [label, address]);

test("a Java server has a LAN and an internet address, and one for Bedrock players with cross-play", () => {
   const java = { port: 25566, publicIp: "2001:db8::1", isBedrock: false, lan: "192.168.1.20" };
   assert.deepEqual(labels(java), [["LAN", "192.168.1.20:25566"], ["Internet", "[2001:db8::1]:25566"]]);
   assert.deepEqual(labels({ ...java, bedrockPort: 19133, bedrockAddress: "203.0.113.5" })[2], ["Bedrock", "203.0.113.5:19133"]);
});

test("a failed lookup is unavailable, and one that isn't done is unknown", () => {
   assert.equal(labels({ port: 1, publicIp: null, isBedrock: false, lan: null })[1][1], null);
   assert.equal(labels({ port: 1, isBedrock: false, lan: null })[1][1], undefined);
});

test("a Bedrock server only has the address it sends players to", () => {
   assert.deepEqual(labels({ port: 19140, publicIp: "203.0.113.5", bedrockAddress: "192.168.1.20", bedrockPort: 19140, isBedrock: true, lan: "192.168.1.9" }), [["Address", "192.168.1.20:19140"]]);
});
