use "../utf8"
use "uri"
use "net"
use h = "stallion"
use "github_rest_api/request"
use "json"
use "collections"

actor _Listener is TCPListenerActor
  var _tcp: TCPListener = TCPListener.none()
  let _auth: TCPServerAuth
  let _config: h.ServerConfig
  let _tools: _Tools
  let _creds: Credentials
  let _env: Env

  new create(env: Env, tools: _Tools, creds: Credentials) =>
    _env = env
    _tools = tools
    _creds = creds
    let auth = TCPListenAuth(env.root)
    _auth = TCPServerAuth(auth)
    _config =
      h.ServerConfig(
        "127.0.0.1",
        "8000" where
        max_body_size' = 2_097_152,
        max_pending_responses' = 4)
    _tcp = TCPListener(auth, "127.0.0.1", "8000", this)

  fun ref _listener(): TCPListener => _tcp

  fun ref _on_accept(fd: U32): TCPConnectionActor =>
    _Server(_auth, fd, _config, _tools, _creds, _env.err)

  fun ref _on_listen_failure() =>
    _env.err.print("Cannot listen on 127.0.0.1:8000")
    _env.exitcode(1)

actor _Server is h.HTTPServerActor
  var _http: h.HTTPServer = h.HTTPServer.none()
  let _tools: _Tools
  let _creds: Credentials
  let _log: OutStream
  var _body: String iso = recover String end
  let _pending: Map[U64, (h.Responder, Bool)] = _pending.create()
  var _next: U64 = 0

  new create(
    auth: TCPServerAuth,
    fd: U32,
    config: h.ServerConfig,
    tools: _Tools,
    creds: Credentials,
    log: OutStream)
  =>
    _tools = tools
    _creds = creds
    _log = log
    _http = h.HTTPServer(auth, fd, this, config)

  fun ref _http_connection(): h.HTTPServer => _http

  fun ref on_closed() =>
    _pending.clear()
    _body = recover String end

  fun ref on_body_chunk(data: Array[U8] val) => _body.append(data)

  fun ref on_request_complete(req: h.Request val, res: h.Responder) =>
    let body: String val = _body = recover String end
    let path = req.uri.path
    let cors = path == "/evaluate.json"
    if cors or (path == "/compile.json") or (path == "/gist.json") then
      if cors and (req.method is h.OPTIONS) then
        _send(res, h.StatusOK, "", "", true)
      elseif req.method isnt h.POST then
        _send(res, h.StatusMethodNotAllowed, "", "", cors)
      else
        _post(req, res, body, cors)
      end
      return
    end
    (let data, let mime) =
      match path
      | "/" => (Assets.html(), "text/html")
      | "/static/web.js" => (Assets.js(), "application/javascript")
      | "/static/mode-pony.js" => (Assets.mode(), "application/javascript")
      | "/static/web.css" => (Assets.css(), "text/css")
      else
        _send(res, h.StatusNotFound)
        return
      end
    if (req.method is h.GET) or (req.method is h.HEAD) then
      _send(res, h.StatusOK, data, mime, false, req.method is h.HEAD)
    else
      _send(res, h.StatusMethodNotAllowed where allow_get = true)
    end

  fun ref _post(
    req: h.Request val,
    res: h.Responder,
    body: String,
    cors: Bool)
  =>
    try
      let header = req.headers.get("content-type") as String
      if not _JSONMediaType(header) then error end
    else
      _send(res, h.StatusUnsupportedMediaType, "", "", cors)
      return
    end
    let doc = _Fields(req.uri.path)
    let parser = JSONTokenParser(doc, JSONParseLimits(128, 2_097_152))
    try
      if not UTF8.valid(body) then error end
      parser.feed(body)?
      parser.finish()?
      if parser.incomplete() or not doc.single() then error end
    else
      _send(res, h.StatusBadRequest, "", "", cors)
      return
    end
    try
      let obj = doc.values()?
      let code = obj("code")? as String
      let id = _next = _next + 1
      if req.uri.path == "/gist.json" then
        let base = ParseURI(obj("base_url")? as String) as URI val
        let scheme = (base.scheme as String).lower()
        if (scheme == "http") or (scheme == "https") then
          let host = (base.authority as URIAuthority val).host
          if host == "" then error end
          if not host.at("[") then
            let decoded = PercentDecode(host) as String
            if not UTF8.valid(decoded) then error end
            for b in decoded.values() do
              if (b <= 0x20) or (b == 0x7f) then error end
              match b
              | '#' | '%' | '/' | ':' | '<' | '>' | '?' | '@'
              | '[' | '\\' | ']' | '^' | '|' => error
              end
            end
          end
        end
        let branch = obj("branch")? as String
        _Share(_creds, code, base, branch, this, id)
      else
        let image =
          match obj.get_or_else("branch", None)
          | None => "ponylang-playpen:latest"
          | "release" => "ponylang-playpen:latest"
          | "regions" => "plietar/ponylang-playpen:regions"
          else error
          end
        let operation = _OperationFor(req.uri.path, obj)?
        _Sandbox(_tools, image, code, operation, this, id)
      end
      _pending(id) = (res, cors)
    else
      _send(res, h.StatusUnprocessableEntity, "", "", cors)
    end

  be _reply(id: U64, json: (JSONObject | String)) =>
    try
      (_, (let res, let cors)) = _pending.remove(id)?
      match \exhaustive\ json
      | let obj: JSONObject =>
        _send(res, h.StatusOK, obj.print(), "application/json", cors)
      | let failure: String =>
        _log.print(failure)
        _send(res, h.StatusInternalServerError, "", "", cors)
      end
    end

  fun _send(
    res: h.Responder,
    status: h.Status,
    body: String = "",
    mime: String = "",
    cors: Bool = false,
    head: Bool = false,
    allow_get: Bool = false)
  =>
    let headers = h.ResponseBuilder(status)
      .add_header("Content-Length", body.size().string())
    if status is h.StatusMethodNotAllowed then
      let allow = if allow_get then "GET, HEAD" else "POST" end
      headers.add_header("Allow", allow)
    elseif mime != "" then headers.add_header("Content-Type", mime) end
    if cors then
      let origin = "https://tutorial.ponylang.io"
      headers.add_header("Access-Control-Allow-Origin", origin)
      headers.add_header(
        "Vary",
        "origin, access-control-request-method, access-control-request-headers")
    end
    let response = headers.finish_headers()
    if not head then response.add_chunk(body) end
    res.respond(response.build())
