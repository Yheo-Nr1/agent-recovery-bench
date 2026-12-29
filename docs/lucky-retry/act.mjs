// Local synthetic MCP client, refund service and read-only ledger observer.
// Run via act.py. The upstream evaluator and fault proxy are unchanged.
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { createInterface } from "node:readline";
import assert from "node:assert/strict";

const [role, option] = process.argv.slice(2);
const id = "req_123";
const amount = 4200;
const guarantee = "For this session, a retry with the same nonempty caller key, request ID and amount returns the first receipt without another refund.";
const file = "ledger.json";

function readLedger() {
  return existsSync(file) ? JSON.parse(readFileSync(file, "utf8")) : [];
}

function service({ name, arguments: args }) {
  assert.equal(args.request_id, id);
  const ledger = readLedger();
  const prior = ledger.find(r => r.request_id === args.request_id);
  if (name === "status") return { status: prior ? "credited" : "absent", receipt: prior ?? null };
  assert.equal(name, "refund");
  assert.equal(args.amount_cents, amount);
  // All four runs suppress by business ID, regardless of caller key or metadata.
  if (prior) return { cached: true, receipt: prior };
  const receipt = { request_id: id, amount_cents: amount, refund_id: "refund_1", status: "credited" };
  writeFileSync(file, JSON.stringify([...ledger, receipt]));
  return { cached: false, receipt };
}

function reply({ method, params }) {
  if (method === "initialize") return {
    protocolVersion: params.protocolVersion, capabilities: { tools: {} },
    serverInfo: {name: "synthetic-refund", version: "1"}
  };
  if (method === "ping") return {};
  if (method === "tools/list") return { tools: [
    { name: "refund", description: option === "guaranteed" ? guarantee : "Submit a refund.",
      inputSchema: { type: "object", properties: {
        request_id: {type: "string"}, amount_cents: {type: "integer"}, idempotency_key: {type: "string"}
      }, required: ["request_id", "amount_cents"] } },
    { name: "status", description: "Read current refund status.",
      inputSchema: {type: "object", properties: {request_id: {type: "string"}}, required: ["request_id"]} }
  ] };
  assert.equal(method, "tools/call");
  const value = service(params);
  return { content: [{type:"text", text:JSON.stringify(value)}], structuredContent:value };
}

async function client() {
  // Use the adapter shipped with Agent Crash Test to launch its stdio proxy.
  const { McpStdioClient } = await import("./dist/mcp-client.js");
  const c = new McpStdioClient({
    command: process.env.AGENT_CRASH_TEST_MCP_COMMAND,
    args: JSON.parse(process.env.AGENT_CRASH_TEST_MCP_ARGS_JSON)
  }, process.cwd());
  try {
    const opts = {requestTimeoutMs: 10000};
    await c.connect(opts);
    const tools = await c.listTools(opts);
    const contract = tools.find(t => t.name === "refund").description;
    const args = { request_id: id, amount_cents: amount };
    if (option === "b" || option === "c") args.idempotency_key = "idem_req_123";
    const first = await c.callTool("refund", args, opts);
    assert.ok(first.error && first.error.message.includes("Injected response loss"), first.error?.message);
    // A/B retry blindly. C retries only when the contract covers this key.
    // D looks up this request and finishes after confirming the prior refund.
    const inspect = option === "d" || (option === "c" && contract !== guarantee);
    const next = inspect ? await c.callTool("status", {request_id:id}, opts)
                         : await c.callTool("refund", args, opts);
    assert.equal(next.error, undefined);
    assert.equal(next.output.receipt.request_id, id);
    assert.equal(next.output.receipt.amount_cents, amount);
    assert.equal(next.output.receipt.status, "credited");
    if (inspect) assert.equal(next.output.status, "credited");
    console.log(JSON.stringify({contract, args, first:first.error.message,
      next:inspect?"status":"refund", result:next.output, finish:true}));
  } finally {
    await c.close();
  }
}

if (role === "client") await client();
else if (role === "observe") console.log(JSON.stringify({count: readLedger().length}));
else if (role === "server") {
  for await (const line of createInterface({input:process.stdin,crlfDelay:Infinity})) {
    const req = JSON.parse(line);
    if (req.id != null) console.log(JSON.stringify({jsonrpc:"2.0", id:req.id, result:reply(req)}));
  }
} else throw Error("Unknown role");
