use "github_rest_api"
use "github_rest_api/request"
use "json"
use "uri"

primitive _Share
  fun apply(
    creds: Credentials,
    code: String,
    base: URI val,
    branch: String,
    server: _Server,
    id: U64)
  =>
    let endpoint =
      ifdef "test_github" then
        "https://localhost:18443/gists"
      else
        "https://api.github.com/gists"
      end
    let description = "Shared via Pony Playground"
    let files: Array[(String, String)] val = [("main.pony", code)]
    CreateGist.by_url(endpoint, files, creds, description, true)
      .next[None]({(created: GistOrError)(server, id) =>
        try
          let gist = created as Gist
          let builder = URIBuilder.from(base).add_query_param("gist", gist.id)
          if (base.path == "") and (base.authority isnt None) then
            builder.set_path("/")
          end
          if branch != "release" then
            builder.add_query_param("branch", branch)
          end
          let url = (builder.build() as URI val).string()
          let text: String val = description + " (" + url + ")"
          UpdateGist.by_url(endpoint + "/" + gist.id, [], creds, text)
            .next[None](
              {(updated: GistOrError) =>
                match updated
                | let g: Gist =>
                  let response = JSONObject
                    .update("gist_id", g.id)
                    .update("gist_url", g.html_url)
                    .update("play_url", url)
                  server._reply(id, response)
                else server._reply(id, "GitHub Gist update failed")
                end
              })
        else
          server._reply(id, "GitHub Gist creation failed")
        end
      })
