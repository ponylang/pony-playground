use @access[I32](path: Pointer[U8] tag, mode: I32)
use "../capture"
use "net"
use "files"
use "github_rest_api/request"

actor Main
  new create(env: Env) =>
    var token = ""
    var path = "/usr/local/bin:/usr/bin:/bin"
    for entry in env.vars.values() do
      if entry.at("GITHUB_TOKEN=") then token = entry.trim(13) end
      if entry.at("PATH=") then path = entry.trim(5) end
    end
    try
      let github = MakeGitHubToken(token) as GitHubToken
      let context =
        ifdef "test_github" then
          try
            let cert = FilePath(FileAuth(env.root), "cert.pem")
            recover val
              SSLContext
                .> set_client_verify(true)
                .> set_authority(cert)?
            end
          else
            env.err.print("Cannot load the test certificate.")
            env.exitcode(1)
            return
          end
        else
          None
        end
      let creds = Credentials(TCPConnectAuth(env.root), github, context)
      let tools = _Tools(env, path)
      tools.highlight(
        ["pygmentize"; "-V"],
        "",
        {(r: (Result | None)) =>
          match r
          | let result: Result if result.success =>
            _Listener(env, tools, creds)
          else
            env.err.print("Cannot run pygmentize.")
            env.exitcode(1)
          end
        } val)
    else
      env.err.print("Missing or invalid GITHUB_TOKEN.")
      env.exitcode(1)
    end

class val _Tools
  let docker: Command
  let highlight: Command

  new val create(env: Env, path: String) =>
    let vars: Array[String] val = ["PATH=" + path]
    let docker_vars: Array[String] val =
      recover val
        let settings: Array[String] = ["PATH=" + path]
        for entry in env.vars.values() do
          if entry.at("DOCKER_") or entry.at("HOME=") or
            entry.at("XDG_RUNTIME_DIR=") or entry.at("SSH_AUTH_SOCK=")
          then
            settings.push(entry)
          end
        end
        settings
      end
    docker = Command(env.root, _find(path, "docker"), docker_vars)
    highlight = Command(env.root, _find(path, "pygmentize"), vars)

  fun tag _find(path: String, name: String): String =>
    for dir in path.split(":").values() do
      if dir.at("/") then
        let candidate = dir + "/" + name
        if @access(candidate.cstring(), I32(1)) == 0 then
          return candidate
        end
      end
    end
    "/usr/bin/" + name
