import assert from "node:assert/strict";
import test from "node:test";
import { createHash } from "node:crypto";
import { mkdtemp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { execute, models } from "../tools/b7-hosted.mjs";

const sha = input => createHash("sha256").update(input).digest("hex");

async function fixture(t) {
  const dir = await mkdtemp(join(tmpdir(), "b7-transport-"));
  t.after(() => rm(dir, {recursive:true,force:true}));
  const bytes=Buffer.from("local transport fixture");
  await writeFile(join(dir,"page.png"),bytes);
  const image={kind:"original",sha256:sha(bytes),file:"page.png",width:960,height:880,mime:"image/png"};
  const rows=Array.from({length:48},(_,i)=>({
    id:"q"+i,pageId:"p"+Math.floor(i/2),question:i%2?"How many units are listed for ELM?":"What is the total number of units?",
    original:image,first:image,retry:false,
  }));
  const views=rows.map(r=>JSON.stringify(r)).join("\n")+"\n";
  const hosted=await readFile(new URL("../tools/b7-hosted.mjs",import.meta.url),"utf8");
  const freeze=JSON.stringify({viewsSha256:sha(views),hostedSha256:sha(hosted.replaceAll("\r\n","\n")),
    capMicroUSD:500000,plannedCalls:96});
  await writeFile(join(dir,"views.jsonl"),views);
  await writeFile(join(dir,"freeze.json"),freeze);
  return {provider:"openai",freeze:join(dir,"freeze.json"),"freeze-sha":sha(freeze),views:join(dir,"views.jsonl"),
    images:dir,"journal-dir":dir,"approve-usd":"0.50"};
}

function transport(log, status=200) {
  return async (url,opts)=>{
    assert.equal(opts.redirect,"error");
    log.push(opts.method??"GET");
    if(!opts.method) return Response.json({id:models.openai.id});
    assert.equal(url,models.openai.url);
    const request=JSON.parse(opts.body);
    assert.equal(request.max_tokens,40);
    return status===200 ? Response.json({model:models.openai.id,choices:[{finish_reason:"stop",message:{content:"25"}}],
      usage:{prompt_tokens:333,completion_tokens:3}}) : Response.json({error:{code:"insufficient_quota"}},{status});
  };
}
const fake=()=>({apiKey:"local-testing-only"});

test("a completed roster cannot be repurchased when restarted",async t=>{
  const args=await fixture(t), logs=[];
  await execute(args,transport(logs),fake);
  const count=logs.length;
  assert.equal(logs.filter(m=>m==="POST").length,48);
  await execute(args,transport(logs),fake);
  assert.equal(logs.length,count);
});

test("a failed request blocks respend and an existing lock blocks dispatch",async t=>{
  const args=await fixture(t),logs=[];
  const lock=join(args["journal-dir"],"b7-paid.lock");
  await mkdir(lock);
  await assert.rejects(execute(args,transport(logs),fake), /EEXIST/);
  await rm(lock,{recursive:true});
  await assert.rejects(execute(args,transport(logs,429),fake),/no retry/);
  await assert.rejects(execute(args,transport(logs),fake),/reconciliation/);
  assert.deepEqual(logs,["GET","POST"]);
  assert.equal((await readFile(join(args["journal-dir"],"journal.jsonl"),"utf8")).trim().split("\n").length,2);
});
