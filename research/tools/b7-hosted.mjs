// Execute the frozen B7 roster once per model. No model substitution or transport retries.
import { createHash } from "node:crypto";
import { open, mkdir, readFile, realpath, rmdir } from "node:fs/promises";
import { isAbsolute, join, relative, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { parseArgs } from "node:util";
import { loadEnv } from "../src/env.mjs";

export const models = {
  openai: { id: "gpt-4o-2024-11-20", url: "https://api.openai.com/v1/chat/completions", reserve: 4150, input: 1500 },
  anthropic: { id: "claude-haiku-4-5-20251001", url: "https://api.anthropic.com/v1/messages", reserve: 2200, input: 2000 },
};
const cap = 500000;
const system = "You answer a question about the attached image. Reply with only the answer value, without explanation or extra words. If the answer cannot be read in the image, reply UNREADABLE.";
const sha = bytes => createHash("sha256").update(bytes).digest("hex");
const canonical = text => text.replaceAll("\r\n", "\n");
function check(ok, msg) { if (!ok) throw new Error(msg); }
const key = row => [row.provider, row.id, row.stage].join("/");
const hex = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);

export function buildBody(provider, question, mime, image) {
  check(/^(?:What is the total number of units\?|Which site has the maximum units\?|How many units are listed for (?:CEDAR|PINE|ELM|MAPLE|BIRCH|ASPEN)\?)$/.test(question), "unexpected prompt");
  check(/^[\x20-\x7e]+$/.test(system + question) && Buffer.byteLength(system + question) <= 384 && ["image/png","image/jpeg"].includes(mime), "input bounds exceeded");
  const base = { model: models[provider].id, max_tokens: 40, temperature: 0 };
  const data = image.toString("base64");
  if (provider === "openai") {
    return {...base, messages:[{role:"system", content:system}, {role:"user",content:[
      {type:"text",text:question}, {type:"image_url",image_url:{url:`data:${mime};base64,${data}`,detail:"high"}}]}]};
  }
  return {...base,system,messages:[{role:"user",content:[
    {type:"image",source:{type:"base64",media_type:mime,data}}, {type:"text",text:question}]}]};
}

export function planCalls(rows, provider) {
  const calls = [];
  for (const row of rows) {
    const retry = row.first.kind === "crop" && /\b(?:total|maximum)\b/i.test(row.question);
    check(retry === row.retry, "invalid frozen retry");
    for (const stage of retry ? ["first","retry"] : ["first"]) {
      const view = stage === "retry" ? row.original : row.first;
      calls.push({provider, model:models[provider].id, id:row.id,stage,imageSha256:view.sha256,question:row.question,view});
    }
  }
  return calls;
}

export function validateUsage(provider, u) {
  for (const f of ["inputTokens","outputTokens","cachedInputTokens"]) {
    check(Number.isSafeInteger(u[f]) && u[f] >= 0, "invalid usage");
  }
  check(u.inputTokens > 0 && u.inputTokens <= models[provider].input && u.outputTokens <= 40, "usage outside reservation");
  check(u.cachedInputTokens <= u.inputTokens && (provider === "openai" || !u.cachedInputTokens), "unexpected cached usage");
}

export function price(provider, u) {
  validateUsage(provider,u);
  return provider === "openai"
    ? (u.inputTokens-u.cachedInputTokens)*2500 + u.cachedInputTokens*1250 + u.outputTokens*10000
    : u.inputTokens*1000 + u.outputTokens*5000; // integer nano-USD.
}

export function reconcile(events, roster) {
  const expected = new Map(roster.map(r=>[key(r),r]));
  check(expected.size === roster.length, "duplicate roster entry");
  const done = new Set();
  let active = null, reserved = 0, cost = 0;
  for (const event of events) {
    const k = key(event), r = expected.get(k);
    check(r && r.model === event.model && r.imageSha256 === event.imageSha256, "foreign or altered journal entry");
    if (event.event === "reserved") {
      check(!active && !done.has(k) && event.reserveMicroUSD === models[r.provider].reserve, "duplicate or invalid reservation");
      check(r.stage !== "retry" || done.has(key({...r,stage:"first"})), "missing first request");
      reserved += event.reserveMicroUSD;
      check(reserved <= cap, "lifetime reservation cap exceeded");
      active = k;
    } else {
      check(event.event === "response" && active === k, "unresolved or unexpected request; manual reconciliation required");
      check(typeof event.text === "string" && event.text.trim(), "ungradable response");
      cost += price(r.provider,event.usage);
      done.add(k); active = null;
    }
  }
  check(!active, "unresolved reservation; manual reconciliation required");
  return {done,reserved,cost};
}

async function verifiedImage(root, view) {
  check(Number.isInteger(view.width) && view.width>0 && view.width<=960 &&
        Number.isInteger(view.height) && view.height>0 && view.height<=880, "invalid image dimensions");
  const path = await realpath(resolve(root,view.file));
  const rel = relative(root,path);
  check(rel && !rel.startsWith("..") && !isAbsolute(rel) && hex(view.sha256),"unexpected image path");
  const bytes=await readFile(path);
  check(sha(bytes)===view.sha256,"image hash mismatch");
  return bytes;
}

function extract(provider, json) {
  check(json.model === models[provider].id, "snapshot mismatch");
  const u=json.usage;
  check(u && typeof u === "object","missing usage");
  if(provider === "openai"){
    const c=json.choices;
    check(c?.length===1 && c[0].finish_reason==="stop" && !c[0].message?.refusal, "unexpected completion status");
    return {text:c[0].message.content,usage:{inputTokens:u.prompt_tokens,outputTokens:u.completion_tokens,
      cachedInputTokens:u.prompt_tokens_details?.cached_tokens ?? 0}};
  }
  check(json.stop_reason==="end_turn" && json.content?.length===1 && json.content[0].type==="text", "unexpected completion status");
  check(!(u.cache_creation_input_tokens || u.cache_read_input_tokens), "unexpected Claude cache usage");
  return {text:json.content[0].text,usage:{inputTokens:u.input_tokens,outputTokens:u.output_tokens,cachedInputTokens:0}};
}

async function readInputs(args) {
  const ledgerPlan=await readFile(args.freeze,"utf8");
  check(hex(args["freeze-sha"]) && sha(canonical(ledgerPlan))===args["freeze-sha"], "freeze hash mismatch");
  const freeze=JSON.parse(ledgerPlan);
  const views=await readFile(args.views,"utf8");
  check(sha(canonical(views))===freeze.viewsSha256 && freeze.capMicroUSD===cap &&
        freeze.hostedSha256===sha(canonical(await readFile(fileURLToPath(import.meta.url),"utf8"))), "execution pins differ");
  const rows=views.trimEnd().split("\n").map(l=>JSON.parse(l));
  check(rows.length===48 && new Set(rows.map(r=>r.id)).size===48 && new Set(rows.map(r=>r.pageId)).size===24,"invalid roster size");
  const roster=Object.keys(models).flatMap(p=>planCalls(rows,p));
  check(roster.length<=144 && roster.length===freeze.plannedCalls && roster.reduce((v,r)=>v+models[r.provider].reserve,0)<=cap,"roster exceeds approval");
  return {roster,root:await realpath(args.images)};
}

async function append(log, record) {
  await log.write(JSON.stringify(record)+"\n");
  await log.sync();
}

export async function execute(args, transport=fetch, credentials=loadEnv) {
  const provider=args.provider;
  check(Object.hasOwn(models,provider) && args["approve-usd"]==="0.50","exact experiment approval required");
  const {roster,root}=await readInputs(args);
  const folder=await realpath(args["journal-dir"]);
  const lock=join(folder,"b7-paid.lock");
  await mkdir(lock);
  let log;
  try {
    const filename=join(folder,"journal.jsonl");
    log=await open(filename,"a+");
    const history=await readFile(filename,"utf8");
    check(!history || history.endsWith("\n"),"truncated journal");
    const events=history.split("\n").filter(Boolean).map(l=>JSON.parse(l));
    check(events.every(e=>e.freezeSha256===args["freeze-sha"]), "journal belongs to another frozen study");
    const state=reconcile(events,roster);
    const todo=roster.filter(r=>r.provider===provider && !state.done.has(key(r)));
    if(!todo.length) return;
    const env=credentials();
    const secret=provider==="openai" ? env.apiKey : env.anthropicKey;
    check(secret,"provider credential missing");
    const headers=provider==="openai" ? {authorization:"Bearer "+secret} : {"x-api-key":secret,"anthropic-version":"2023-06-01"};
    const base=provider==="openai" ? "https://api.openai.com/v1/models/" : "https://api.anthropic.com/v1/models/";
    const access=await transport(base+models[provider].id,{headers,redirect:"error",signal:AbortSignal.timeout(15000)});
    check(access.ok && (await access.json()).id===models[provider].id,`model access unavailable HTTP ${access.status}`);
    for(const call of todo){
      const {question,view,...identity}=call;
      const bytes=await verifiedImage(root,view);
      const body=JSON.stringify(buildBody(provider,question,view.mime,bytes));
      const entry={...identity,freezeSha256:args["freeze-sha"],payloadSha256:sha(body)};
      const reservation=models[provider].reserve;
      check(state.reserved+reservation<=cap && state.cost<=state.reserved*1000,"budget exhausted");
      await append(log,{...entry,event:"reserved",reserveMicroUSD:reservation});
      state.reserved+=reservation;
      // An interrupted or rejected inference may have been billed. Never resend it.
      let response, json;
      try {
        response=await transport(models[provider].url,{method:"POST",headers:{...headers,"content-type":"application/json"},
          redirect:"error",signal:AbortSignal.timeout(60000),body});
      } catch {
        await append(log,{...entry,event:"unknown",reason:"connection_or_timeout"});
        throw new Error("unknown delivery; manual reconciliation required");
      }
      try {
        json=await response.json();
      } catch {
        await append(log,{...entry,event:"unknown",reason:"unparseable_response",httpStatus:response.status});
        throw new Error("unknown billed response; manual reconciliation required");
      }
      if(!response.ok){
        const code=json.error?.code??json.error?.type;
        const safe=typeof code==="string" && /^[a-z_]{1,60}$/.test(code) ? code : "provider_error";
        await append(log,{...entry,event:"failed",httpStatus:response.status,code:safe});
        throw new Error(`paid request HTTP ${response.status} ${safe}; no retry`);
      }
      let result;
      try {
        result=extract(provider,json);
        check(typeof result.text==="string" && result.text.trim(),"empty model response");
        const cost=price(provider,result.usage);
        check(cost<=reservation*1000,"charge exceeds reservation");
        state.cost+=cost;
      } catch(error){
        await append(log,{...entry,event:"deviation",returnedModel:json.model,reportedUsage:json.usage,reason:error.message});
        throw error;
      }
      await append(log,{...entry,event:"response",...result});
      state.done.add(key(call));
      if(state.done.size%12===0) console.log("confirmed responses",state.done.size);
    }
  } finally {
    await log?.close();
    await rmdir(lock);
  }
}

if(process.argv[1] && pathToFileURL(resolve(process.argv[1])).href===import.meta.url){
  const names=["provider","freeze","freeze-sha","views","images","journal-dir","approve-usd"];
  const {values}=parseArgs({options:Object.fromEntries(names.map(n=>[n,{type:"string"}]))});
  execute(values).catch(error=>{console.error(error.message);process.exitCode=1;});
}
