"""
Capture a child process and limit its combined output.
"""
use "backpressure"
use "files"
use "process"

class val Result
  """
  The captured byte strings and the outcome of a completed child process.
  """
  let success: Bool
  let stdout: String
  let stderr: String
  let exceeded: Bool

  new val create(ok: Bool, out: String, err: String, overflow: Bool) =>
    """
    An overflow makes the result unsuccessful even if the child exits with 0.
    """
    success = ok and not overflow
    stdout = out
    stderr = err
    exceeded = overflow

class val Command
  """
  Run a fixed executable with an explicit environment. The limit covers both
  streams. On overflow, Command calls overflow once and continues to read
  both streams.
  """
  let _path: FilePath
  let _auth: StartProcessAuth
  let _pressure: ApplyReleaseBackpressureAuth
  let _vars: Array[String] val

  new val create(root: AmbientAuth, path: String, vars: Array[String] val) =>
    """
    Resolve the executable path once. Each invocation uses the same environment.
    """
    _path = FilePath(FileAuth(root), path)
    _auth = StartProcessAuth(root)
    _pressure = ApplyReleaseBackpressureAuth(root)
    _vars = vars

  fun apply(
    args: Array[String] val,
    input: String,
    done: {((Result | None))} val,
    limit: USize = USize.max_value(),
    overflow: {()} val = {() => None } val)
  =>
    """
    Include the program name in args. Write input to stdin and close it.
    Call done with the result after exit, or None on a process error.
    """
    let notify = _Capture(done, limit, overflow)
    let child' =
      StartProcess(_auth, _pressure, consume notify, _path, args, _vars)
    match \exhaustive\ child'
    | let child: ProcessMonitor =>
      if input.size() > 0 then child.write(input) end
      child.done_writing()
    | let failure: ProcessError => done(None)
    end

class _Capture is ProcessNotify
  let _done: {((Result | None))} val
  let _overflow: {()} val
  var _remaining: USize
  var _out: String iso = recover String end
  var _err: String iso = recover String end
  var _exceeded: Bool = false
  var _failed: Bool = false

  new iso create(
    done: {((Result | None))} val,
    limit: USize,
    overflow: {()} val)
  =>
    _done = done
    _remaining = limit
    _overflow = overflow

  fun ref stdout(process: ProcessMonitor ref, data: Array[U8] iso) =>
    let n = _retain(data.size())
    _out.append(consume data, 0, n)

  fun ref stderr(process: ProcessMonitor ref, data: Array[U8] iso) =>
    let n = _retain(data.size())
    _err.append(consume data, 0, n)

  fun ref _retain(size: USize): USize =>
    let n = size.min(_remaining)
    _remaining = _remaining - n
    if (size > n) and not _exceeded then
      _exceeded = true
      _overflow()
    end
    n

  fun ref failed(process: ProcessMonitor ref, err: ProcessError) =>
    _failed = true
    if err.error_type is WaitpidError then _done(None) end

  fun ref dispose(process: ProcessMonitor ref, status: ProcessExitStatus) =>
    if _failed then
      _done(None)
    else
      let ok =
        match status
        | let exit: Exited => exit.exit_code() == 0
        else false
        end
      let out: String val = _out = recover String end
      let err: String val = _err = recover String end
      _done(Result(ok, out, err, _exceeded))
    end
