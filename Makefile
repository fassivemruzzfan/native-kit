BLOOD ?= $(HOME)/.local/bin/blood
export BLOOD RUSTC
MACOSX_DEPLOYMENT_TARGET ?= 14.0
export MACOSX_DEPLOYMENT_TARGET
ifeq ($(shell uname -m),x86_64)
BLOOD_CPU ?= generic
export BLOOD_CPU
endif
.PHONY: all check test bench clean
all:
	mkdir -p build
	"$$BLOOD" build cli.main --release -o build/bnk
	"$$BLOOD" build kit.cabi --release --emit cdylib --emit-header build/bnk.h -o build/libbnk.dylib
check:
	"$$BLOOD" check
	"$$BLOOD" lint
test: adapters check test-media
	clang -fobjc-arc -Wall -Wextra -Werror tests/background.m -framework AppKit -framework CoreGraphics -o build/background
	BLOOD_NO_VERDICT_CACHE=1 "$$BLOOD" test --release --all-reaching
	python3 tests/integration.py
bench: all
	python3 bench/run.py
clean:
	rm -rf build

RUSTC ?= $(HOME)/.cargo/bin/rustc
NODE_INCLUDE ?= $(shell node -p 'require("path").resolve(process.execPath,"../../include/node")')
LINK = -Ibuild -Lbuild -lbnk -Wl,-rpath,@loader_path
.PHONY: adapters package verify
package: adapters
	python3 sdk/package.py
verify: test package

adapters: export BNK_NODE_INCLUDE = $(NODE_INCLUDE)
adapters: all
	clang -Wall -Wextra -Werror tests/abi.c $(LINK) -o build/abi
	clang -Wall -Wextra -Werror -bundle -undefined dynamic_lookup "-I$$BNK_NODE_INCLUDE" examples/node.c $(LINK) -o build/bnk.node
	cp sdk/node/index.mjs build/index.mjs
	"$$RUSTC" --edition 2021 -Dwarnings examples/embed.rs -L build -C link-arg=-Wl,-rpath,@loader_path -o build/embed

# Independent of the Blood bootstrap, WebKit, a GPU and a logged-in GUI.
.PHONY: test-media test-media-intel
build/media-fallback: tests/media_fallback.m runtime/native/transcode.m runtime/native/host.h
	mkdir -p build
	clang -fobjc-arc -fobjc-arc-exceptions -Wall -Wextra -Werror tests/media_fallback.m \
	  -framework Foundation -framework AVFoundation -framework VideoToolbox -framework CoreMedia \
	  -framework CoreVideo -framework CoreFoundation -o $@
test-media: build/media-fallback
	python3 tests/media_fallback.py $<
test-media-intel: build/media-fallback
	python3 tests/media_fallback.py --require-native-intel $<
