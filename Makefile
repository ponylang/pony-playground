config ?= release
ssl ?= 3.0.x

ifeq ($(config),debug)
  DEBUG := -d
else ifneq ($(config),release)
  $(error Unknown configuration "$(config)")
endif

ifeq ($(ssl),3.0.x)
  SSL := -Dopenssl_3.0.x
else ifeq ($(ssl),libressl)
  SSL := -Dlibressl
else
  $(error Unknown SSL version "$(ssl)")
endif

PONYC := corral run -- ponyc $(SSL)
PONY_SOURCES := $(filter-out playpen/assets.pony,$(wildcard playpen/*.pony))
ASSETS := static/web.html static/web.js static/web.css static/mode-pony.js

.DELETE_ON_ERROR:
.PHONY: build fetch lint test test-server test-web integration clean

build: playpen/assets.pony fetch
	$(PONYC) $(DEBUG) -o build playpen

fetch:
	corral fetch

playpen/assets.pony: $(ASSETS) embed.py
	python3 embed.py > $@

lint: playpen/assets.pony fetch
	corral run -- pony-lint capture utf8 $(PONY_SOURCES)

test: test-server test-web

test-server: playpen/assets.pony fetch
	$(PONYC) -Dtest_github -d -o build/test playpen
	PLAYPEN="$(CURDIR)/build/test/playpen" python3 -m unittest discover -s tests -v

test-web:
	node --test tests/web.test.js

integration: build
	python3 tests/integration.py -v

clean:
	corral clean
	rm -f playpen/assets.pony build/playpen build/test/playpen
