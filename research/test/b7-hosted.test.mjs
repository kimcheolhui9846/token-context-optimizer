import assert from "node:assert/strict";
import test from "node:test";
import { price, buildBody, reconcile, validateUsage, models, planCalls } from "../tools/b7-hosted.mjs";

test("builds one-image clean historical requests without ledger or prior answers", () => {
  const image = Buffer.from("binary");
  const text = "What is the total number of units?";
  const gpt = buildBody("openai", text, "image/png", image);
  assert.equal(gpt.messages.length, 2);
  assert.equal(gpt.messages[1].content.length, 2);
  assert.equal(gpt.messages[1].content[1].image_url.detail, "high");
  const haiku = buildBody("anthropic", text, "image/png", image);
  assert.equal(haiku.messages.length, 1);
  assert.equal(haiku.messages[0].content[0].type, "image");
  assert.equal(haiku.model, models.anthropic.id);
  assert.equal(haiku.max_tokens, 40);
});

test("meters cache-aware prices and rejects invalid or over-reserve usage", () => {
  const u = {inputTokens:200,outputTokens:4,cachedInputTokens:80};
  assert.equal(price("openai",u), 440000);
  assert.throws(() => validateUsage("anthropic",u));
  for(const extra of [{outputTokens:41},{inputTokens:1501},{cachedInputTokens:201},{inputTokens:-1}]) {
    assert.throws(()=>validateUsage("openai",{...u,...extra}));
  }
});

test("reserves before dispatch, blocks ambiguous or duplicated attempts", () => {
  const row={provider:"openai", model:models.openai.id,id:"q001",stage:"first",imageSha256:"a".repeat(64)};
  const order=[{...row}];
  const reserved={...row,event:"reserved",reserveMicroUSD:4150};
  const response={...row,event:"response",text:"123",usage:{inputTokens:100,outputTokens:1,cachedInputTokens:0}};
  assert.equal(reconcile([],order).reserved,0);
  assert.throws(()=>reconcile([reserved],order));
  assert.throws(()=>reconcile([response],order));
  assert.throws(()=>reconcile([reserved,reserved],order));
  assert.throws(()=>reconcile([reserved,{...response,model:"substitute"}],order));
  assert.equal(reconcile([reserved,response],order).reserved,4150);
  assert.throws(()=>reconcile([reserved,{...response,event:"failed"}],order));
});

test("gates the exact retry on prompt and view kind",()=>{
  const original={kind:"original",sha256:"a".repeat(64)},crop={kind:"crop",sha256:"b".repeat(64)};
  const row=(id,q,first,retry)=>({id,question:q,first,original,retry});
  const calls=planCalls([row("q001","What is the total number of units?",crop,true),
    row("q002","Which site has the maximum units?",original,false),
    row("q003","How many units are listed for ELM?",crop,false)],"openai");
  assert.deepEqual(calls.map(c=>c.stage),["first","retry","first","first"]);
  assert.throws(()=>planCalls([row("q001","Which site has the maximum units?",crop,false)],"openai"));
});
