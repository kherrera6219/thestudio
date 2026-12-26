// The one gateway call that the console's own server makes, so page.route cannot answer it:
// a key change has to reach the activity log first. Everything else is unavailable, as if the
// studio's services were off.
import { createServer } from "node:http";

createServer((request, response) => {
  const isLogged = request.method === "POST" && request.url === "/v1/audit/key-changes";
  request.resume();
  request.on("end", () => {
    response.writeHead(isLogged || request.url === "/healthz" ? 200 : 503, { "Content-Type": "application/json" });
    response.end(JSON.stringify(isLogged ? {} : { detail: "The studio's services are off." }));
  });
}).listen(Number(process.argv[2]), "127.0.0.1");
