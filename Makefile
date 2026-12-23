PONYC ?= corral run -- ponyc
FLAGS ?= -Dopenssl_3.0.x

.DELETE_ON_ERROR:
.PHONY: build test integration
build: playpen/assets.pony
	$(PONYC) $(FLAGS) -o build playpen

playpen/assets.pony: static/web.html static/web.js static/web.css static/mode-pony.js embed.py
	python3 embed.py > $@

test: playpen/assets.pony
	$(PONYC) $(FLAGS) -Dtest_github -d -o build/test playpen
	PLAYPEN="$(CURDIR)/build/test/playpen" python3 -m unittest discover -s tests -v
	node --test tests/web.test.js

integration: build
	python3 tests/integration.py -v
