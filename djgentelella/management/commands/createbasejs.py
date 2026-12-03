from pathlib import Path

from django.contrib.staticfiles import finders
from django.core.management import BaseCommand, CommandError


class Command(BaseCommand):
    def handle(self, *args, **options):
        result = finders.find(Path('gentelella/js/widgets.js'))
        if result is None:
            raise CommandError('No static folder found')

        basepath = Path(result.replace('widgets.js', ''))

        basefiles = [
            'form.common.js',
            'chunkedupload.js',
            'friconix.js',
            'formset.js',
            'helper_widget.js',
            'autocompleteSelect2.js',
            'select2_wrap.js',
            'dateranges_gridslider.js',
            'booleanFields.js',
            'editorTinymce.js',
            'gigapixel_storymap.js',
            'mapbased_storymap.js',
            'storyline.js',
            'calendar.js',
            'timeline.js',
            'mediarecord.js',
            'voiceprogressive.js',
            'voicedictation.js',
            'voiceeditortinymce.js',
            'digital_signature.js',
            'api_list.js',
            'tagify.js',
            # maplib.js is the shared engine, so it has to come before the
            # widget that consumes it -- same rule as voiceprogressive.js.
            'maplib.js',
            'mappoint.js',
            'filteredselectmultiple.js',
            # Classes, so they go here and never in jquery_plugins: that block
            # is wrapped in (function($){...})(jQuery) and a class declared
            # inside it would not be reachable. A class declaration is also not
            # hoisted like a function, so nothing else in base.js may touch
            # them at load time -- pages instantiate them on ready.
            'positionsgrid.js',
            'breadcrumbnav.js',
            'gt_api.js',
            'gt_facets.js',
            'lovselect.js',
            'dynamic_actions.js',
            # The form widgets of the catalog. formwidgets.js first: it
            # defines gt_load_script/gt_load_style, which imagecrop.js uses.
            'formwidgets.js',
            'markdowninput.js',
            'imagecrop.js',
            'lovpopup.js',
        ]
        jquery_plugins = [
            'notifications.js',
            'chart.js',
            'map.js',
            'custom.widgets.js',
            'knob.js',
            'fileupload.widget.js',
            'pdfviewer.widget.js',
            'select2related.js',
        ]

        with open(basepath / 'base.js', 'w') as fwriter:
            # load jquery plugins
            fwriter.write('(function($){\n')
            for f in jquery_plugins:
                with open(basepath / 'base' / f, 'r') as rfile:
                    fwriter.write('\n%s\n' % (rfile.read()))
            fwriter.write('})(jQuery)\n')

            # load base files
            for f in basefiles:
                with open(basepath / 'base' / f, 'r') as rfile:
                    fwriter.write('\n%s\n' % (rfile.read()))
