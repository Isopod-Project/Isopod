import assert from "node:assert/strict"
import test from "node:test"

import { resourcePackEnv } from "../src/lib/resourcePackEnv.ts"

test("a Java server forgets the ID of an old pack and keeps its other properties", () => {
  assert.deepEqual(
    resourcePackEnv({ TYPE: "PAPER", RESOURCE_PACK_ID: "old", CUSTOM_SERVER_PROPERTIES: "a=1\nresource-pack-id=old\nb=2", REQUIRE_RESOURCE_PACK: "TRUE", RESOURCE_PACK_ENFORCE: "true", RESOURCE_PACK_PROMPT: "Hi" }, false),
    { TYPE: "PAPER", RESOURCE_PACK_ID: "", CUSTOM_SERVER_PROPERTIES: "resource-pack-id=\na=1\nb=2", RESOURCE_PACK_ENFORCE: "TRUE", RESOURCE_PACK_PROMPT: '{"text":"Hi"}' },
  )
  const saved = resourcePackEnv({ TYPE: "PAPER" }, false)
  assert.deepEqual(resourcePackEnv(saved, false), saved)
})

test("a Bedrock server gets none of it, and loses what earlier versions added", () => {
  assert.deepEqual(resourcePackEnv({ TYPE: "BEDROCK" }, true), { TYPE: "BEDROCK" })
  assert.deepEqual(resourcePackEnv({ TYPE: "BEDROCK", RESOURCE_PACK_ID: "", CUSTOM_SERVER_PROPERTIES: "resource-pack-id=" }, true), { TYPE: "BEDROCK" })
  assert.deepEqual(resourcePackEnv({ CUSTOM_SERVER_PROPERTIES: "resource-pack-id=\nmine=1" }, true), { CUSTOM_SERVER_PROPERTIES: "mine=1" })
})
