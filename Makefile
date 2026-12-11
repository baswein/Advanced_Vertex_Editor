PLUGIN_NAME = advanced_vertex_editor
QGIS4_PYTHON = "/Applications/QGIS.app/Contents/MacOS/python"
QGIS4_PYTHONPATH = "/Applications/QGIS.app/Contents/Resources/qgis/python"
QGIS_PROFILE_PLUGINS = $(HOME)/Library/Application Support/QGIS/QGIS3/profiles/default/plugins
QGIS4_PROFILE_PLUGINS = $(HOME)/Library/Application Support/QGIS/QGIS4/profiles/default/plugins

.PHONY: test package deploy deploy4 i18n-extract i18n-compile clean

test:
	PYTHONPATH=".:$(QGIS4_PYTHONPATH)" $(QGIS4_PYTHON) -m unittest discover -s tests -v

i18n-extract:
	mkdir -p $(PLUGIN_NAME)/i18n
	PYTHONPATH="$(QGIS4_PYTHONPATH)" $(QGIS4_PYTHON) -m PyQt6.lupdate.pylupdate \
		--no-obsolete \
		--ts $(PLUGIN_NAME)/i18n/$(PLUGIN_NAME).ts \
		$$(ls $(PLUGIN_NAME)/i18n/$(PLUGIN_NAME)_*.ts 2>/dev/null | sed 's/^/--ts /') \
		$(PLUGIN_NAME)/*.py

i18n-compile:
	@for f in $(PLUGIN_NAME)/i18n/$(PLUGIN_NAME)_*.ts; do \
		if [ -f "$$f" ]; then \
			$(QGIS4_PYTHON) scripts/compile_qm.py "$$f"; \
		fi; \
	done

package: i18n-compile
	rm -f $(PLUGIN_NAME).zip
	zip -r $(PLUGIN_NAME).zip $(PLUGIN_NAME) -x "*/__pycache__/*" "*.pyc" "*/.DS_Store" "*.ts"

deploy:
	mkdir -p "$(QGIS_PROFILE_PLUGINS)"
	rm -rf "$(QGIS_PROFILE_PLUGINS)/$(PLUGIN_NAME)"
	cp -R $(PLUGIN_NAME) "$(QGIS_PROFILE_PLUGINS)/$(PLUGIN_NAME)"

deploy4:
	mkdir -p "$(QGIS4_PROFILE_PLUGINS)"
	rm -rf "$(QGIS4_PROFILE_PLUGINS)/$(PLUGIN_NAME)"
	cp -R $(PLUGIN_NAME) "$(QGIS4_PROFILE_PLUGINS)/$(PLUGIN_NAME)"

clean:
	rm -f $(PLUGIN_NAME).zip
	find . -type d -name "__pycache__" -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete
