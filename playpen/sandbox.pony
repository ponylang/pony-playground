use "../capture"
use "../utf8"
use "json"
use "time"

actor _Sandbox
  let _tools: _Tools
  let _server: _Server
  let _id: U64
  let _operation: _Operation
  let _timers: Timers = Timers
  var _container: String = ""
  var _stopping: Bool = false
  var _finished: Bool = false
  var _result: (Result | None) = None
  var _failure: (String | None) = None
  var _removed: Bool = false

  new create(
    tools: _Tools,
    image: String,
    code: String,
    operation: _Operation,
    server: _Server,
    id: U64)
  =>
    _tools = tools
    _server = server
    _id = id
    _operation = operation
    let owner: _Sandbox tag = this
    let args: Array[String] val =
      recover val
        let a =
          [ "docker"
            "create"
            "--cap-drop=ALL"
            "--memory=1024m"
            "--net=none"
            "--pids-limit=20"
            "--security-opt=no-new-privileges"
            "--interactive"
            image ]
        match \exhaustive\ operation
        | _Evaluate => a.push("/usr/local/bin/evaluate.sh")
        | _Assembly =>
          a.push("/usr/local/bin/compile.sh")
          a.push("--pass=asm")
        | _IR =>
          a.push("/usr/local/bin/compile.sh")
          a.push("--pass=ir")
        end
        a
      end
    tools.docker(
      args,
      "",
      {(r: (Result | None)) => owner._created(r, code) } val)

  be _created(r: (Result | None), code: String) =>
    try
      let result = r as Result
      if not result.success then error end
      _container = result.stdout.clone() .> strip()
      if _container == "" then error end
    else
      _server._reply(_id, "Docker create failed")
      return
    end
    let owner: _Sandbox tag = this
    _timers(Timer(_Deadline(this), 20_000_000_000))
    _tools.docker(
      ["docker"; "start"; "--attach"; "--interactive"; _container],
      code,
      {(output: (Result | None)) => owner._done(output) } val,
      8 * 1024 * 1024,
      {() => owner._stop() } val)

  be _stop() =>
    if _finished or _stopping then return end
    _stopping = true
    let owner: _Sandbox tag = this
    _tools.docker(
      ["docker"; "stop"; "-t"; "0"; _container],
      "",
      {(r: (Result | None)) => owner._stop_done(r) } val)

  be _stop_done(r: (Result | None)) =>
    try
      if not (r as Result).success then error end
    else
      _failure = "Docker stop failed"
    end
    // Stop can finish before start attaches. Remove the container now so
    // a delayed start cannot run it after the deadline.
    _remove()

  be _done(output: (Result | None)) =>
    _timers.dispose()
    _finished = true
    _result = output
    if not _stopping then
      _remove()
    elseif _removed then
      _respond()
    end

  fun _remove() =>
    let owner: _Sandbox tag = this
    _tools.docker(
      ["docker"; "rm"; "--force"; _container],
      "",
      {(r: (Result | None)) => owner._rm_done(r) } val)

  be _rm_done(r: (Result | None)) =>
    _removed = true
    try
      if not (r as Result).success then error end
    else
      _failure = "Docker removal failed"
    end
    if _finished then _respond() end

  fun _respond() =>
    try
      match _failure
      | let failure: String =>
        _server._reply(_id, failure)
        return
      end
      let result = _result as Result
      let success = result.success and not _stopping
      let stderr =
        if result.exceeded then
          UTF8.lossy(result.stderr) +
            "\nSandbox output exceeded the 8 MiB limit " +
            "(stdout and stderr combined).\n"
        else
          UTF8.lossy(result.stderr)
        end
      if (_operation isnt _Evaluate) and not success then
        _server._reply(_id, JSONObject.update("error", stderr))
        return
      end
      let raw = result.stdout
      let pos = try raw.array().find(0xff)? else raw.size() end
      let output = UTF8.lossy(raw.trim((pos + 1).min(raw.size())))
      match \exhaustive\ _operation
      | _Evaluate =>
        let obj = JSONObject
          .update("success", success)
          .update("compiler", UTF8.lossy(raw.trim(0, pos)))
          .update("stdout", output)
          .update("stderr", stderr)
        _server._reply(_id, obj)
      | _Assembly => _highlight("gas", output)
      | _IR => _highlight("llvm", output)
      end
    else
      _server._reply(_id, "Docker start failed")
    end

  fun _highlight(lexer: String, output: String) =>
    let server = _server
    let id = _id
    _tools.highlight(
      ["pygmentize"; "-l"; lexer; "-f"; "html"],
      output,
      {(r: (Result | None)) =>
        match r
        | let html: Result if html.success =>
          server._reply(id, JSONObject.update("result", html.stdout))
        else server._reply(id, "Pygments failed")
        end
      } val)

class _Deadline is TimerNotify
  let _owner: _Sandbox

  new iso create(owner: _Sandbox) => _owner = owner

  fun ref apply(timer: Timer, count: U64): Bool =>
    _owner._stop()
    false
