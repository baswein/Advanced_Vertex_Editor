PLUGIN_NAME := vertex_o_rama
VERSION := $(shell sed -n 's/^version=//p' $(PLUGIN_NAME)/metadata.txt | head -n 1)

QGIS4_PYTHON ?= $(firstword $(wildcard /Applications/QGIS-final-*.app/Contents/MacOS/python /Applications/QGIS.app/Contents/MacOS/python))
QGIS3_HOME ?= /Applications/QGIS 3-44.app/Contents/Frameworks
QGIS3_PYTHON ?= /Applications/QGIS 3-44.app/Contents/MacOS/python3.12

QGIS_PROFILE_PLUGINS = $(HOME)/Library/Application Support/QGIS/QGIS3/profiles/default/python/plugins
QGIS4_PROFILE_PLUGINS = $(HOME)/Library/Application Support/QGIS/QGIS4/profiles/default/python/plugins

TEST_ENV_COMMON = QT_QPA_PLATFORM=offscreen PYTHONNOUSERSITE=1 HOME=/tmp

.PHONY: lint format test test-qgis3 test-all package deploy deploy4 i18n-extract i18n-compile clean

lint:
	ruff check $(PLUGIN_NAME) tests scripts
	ruff format --check $(PLUGIN_NAME) tests scripts

format:
	ruff check --fix $(PLUGIN_NAME) tests scripts
	ruff format $(PLUGIN_NAME) tests scripts

test:
	@test -n "$(QGIS4_PYTHON)" || { echo "Set QGIS4_PYTHON to your QGIS 4 python executable"; exit 1; }
	$(TEST_ENV_COMMON) QGIS_CUSTOM_CONFIG_PATH=/tmp/qgis_cfg_ave_4 \
		"$(QGIS4_PYTHON)" -s -m unittest discover -s tests -v; \
	rc=$$?; rm -f symbology-style.db; exit $$rc

test-qgis3:
	$(TEST_ENV_COMMON) QGIS_CUSTOM_CONFIG_PATH=/tmp/qgis_cfg_ave_3 \
		PYTHONHOME="$(QGIS3_HOME)" "$(QGIS3_PYTHON)" -s -m unittest discover -s tests -v; \
	rc=$$?; rm -f symbology-style.db; exit $$rc

test-all: test test-qgis3

i18n-extract:
	mkdir -p $(PLUGIN_NAME)/i18n
	"$(QGIS4_PYTHON)" -m PyQt6.lupdate.pylupdate \
		--no-obsolete \
		--ts $(PLUGIN_NAME)/i18n/$(PLUGIN_NAME).ts \
		$$(ls $(PLUGIN_NAME)/i18n/$(PLUGIN_NAME)_*.ts 2>/dev/null | sed 's/^/--ts /') \
		$(PLUGIN_NAME)/*.py

i18n-compile:
	@for f in $(PLUGIN_NAME)/i18n/$(PLUGIN_NAME)_*.ts; do \
		if [ -f "$$f" ]; then \
			"$(QGIS4_PYTHON)" scripts/compile_qm.py "$$f"; \
		fi; \
	done

package: i18n-compile
	mkdir -p dist
	rm -f "dist/$(PLUGIN_NAME)-$(VERSION).zip"
	cp LICENSE "$(PLUGIN_NAME)/LICENSE" && \
	( zip -r "dist/$(PLUGIN_NAME)-$(VERSION).zip" "$(PLUGIN_NAME)" \
		-x "*/__pycache__/*" "*.pyc" "*.pyo" "*/.DS_Store" "*.DS_Store" "*.ts"; \
	  rc=$$?; rm -f "$(PLUGIN_NAME)/LICENSE"; exit $$rc )

deploy:
	mkdir -p "$(QGIS_PROFILE_PLUGINS)"
	rm -rf "$(QGIS_PROFILE_PLUGINS)/$(PLUGIN_NAME)" "$(QGIS_PROFILE_PLUGINS)/advanced_vertex_editor"
	cp -R $(PLUGIN_NAME) "$(QGIS_PROFILE_PLUGINS)/$(PLUGIN_NAME)"

deploy4:
	mkdir -p "$(QGIS4_PROFILE_PLUGINS)"
	rm -rf "$(QGIS4_PROFILE_PLUGINS)/$(PLUGIN_NAME)" "$(QGIS4_PROFILE_PLUGINS)/advanced_vertex_editor"
	cp -R $(PLUGIN_NAME) "$(QGIS4_PROFILE_PLUGINS)/$(PLUGIN_NAME)"

clean:
	rm -rf dist build .pytest_cache symbology-style.db vertex_o_rama.zip advanced_vertex_editor.zip
	find . -type d -name "__pycache__" -prune -exec rm -rf {} +
