use "json"

class _Fields is JSONTokenNotify
  let _path: String
  var _depth: USize = 0
  var _key: String = ""
  var _values: JSONObject = JSONObject
  var _root: Bool = false
  var invalid: Bool = false
  var trailing: Bool = false

  new create(path: String) => _path = path

  fun ref apply(parser: JSONTokenParser, token: JSONToken) =>
    if _depth == 0 then
      if _root then trailing = true end
      _root = true
      if token isnt JSONTokenObjectStart then invalid = true end
    elseif _depth == 1 then
      match token
      | let k: JSONTokenKey =>
        let name = k.value
        if (name == "code") or (name == "branch") or
          ((name == "emit") and (_path == "/compile.json")) or
          ((name == "base_url") and (_path == "/gist.json"))
        then
          if _values.contains(name) then invalid = true end
          _key = name
        else
          _key = ""
        end
      else
        if _key != "" then
          match token
          | let s: JSONTokenString => _values = _values.update(_key, s.value)
          | JSONTokenNull => _values = _values.update(_key, None)
          else invalid = true
          end
          _key = ""
        end
      end
    end
    match token
    | JSONTokenObjectStart => _depth = _depth + 1
    | JSONTokenArrayStart => _depth = _depth + 1
    | JSONTokenObjectEnd => _depth = _depth - 1
    | JSONTokenArrayEnd => _depth = _depth - 1
    end

  fun single(): Bool => _root and not trailing

  fun values(): JSONObject ? =>
    if invalid then error end
    _values

primitive _Evaluate
primitive _Assembly
primitive _IR
type _Operation is (_Evaluate | _Assembly | _IR)

primitive _OperationFor
  fun apply(path: String, obj: JSONObject): _Operation ? =>
    match path
    | "/evaluate.json" => _Evaluate
    | "/compile.json" =>
      match obj("emit")?
      | "asm" => _Assembly
      | "llvm-ir" => _IR
      else error
      end
    else error
    end

primitive _JSONMediaType
  fun apply(header: String): Bool =>
    try
      let mime = header.split(";", 2)(0)?.lower() .> strip(" \t")
      if mime == "application/json" then return true end
      if not (mime.at("application/") and mime.at("+json", -5)) then
        return false
      end
      if mime.size() <= 17 then return false end
      for b in mime.substring(12).values() do
        if (b < 0x21) or (b > 0x7e) then return false end
        match b
        | '(' | ')' | '<' | '>' | '@' | ',' | ':' | '\\' | '"'
        | '/' | '[' | ']' | '?' | '=' | '{' | '}' => return false
        end
      end
      true
    else
      false
    end
