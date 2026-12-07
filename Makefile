PLUGIN_NAME = advanced_vertex_editor
QGIS4_PYTHON = "/Applications/QGIS.app/Contents/MacOS/python"
QGIS4_PYTHONPATH = "/Applications/QGIS.app/Contents/Resources/qgis/python"
QGIS_PROFILE_PLUGINS = $(HOME)/Library/Application Support/QGIS/QGIS3/profiles/default/plugins
QGIS4_PROFILE_PLUGINS = $(HOME)/Library/Application Support/QGIS/QGIS4/profiles/default/plugins

.PHONY: test package deploy deploy4 clean

test:
	PYTHONPATH=".:$(QGIS4_PYTHONPATH)" $(QGIS4_PYTHON) -m unittest discover -s tests -v

package:
	rm -f $(PLUGIN_NAME).zip
	zip -r $(PLUGIN_NAME).zip $(PLUGIN_NAME) -x "*/__pycache__/*" "*.pyc" "*/.DS_Store"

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
