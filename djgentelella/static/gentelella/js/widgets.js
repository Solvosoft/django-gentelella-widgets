document.formset = [];

/* Prevent Bootstrap 5 from stealing focus when TinyMCE opens its own dialogs
   (e.g. insert link, insert image). Without this, typing in TinyMCE dialogs
   inside a Bootstrap modal is impossible. */
document.addEventListener('focusin', function(e) {
    if (e.target.closest('.tox-tinymce-aux, .moxman-window, .tam-assetmanager-root')) {
        e.stopImmediatePropagation();
    }
}, true);

/* Registers the initializer of a widget (function (jQuery elements)), before or
   after this file: one registered earlier is kept over the built-in of its
   name. Assigning to document.gtwidgets, once this file ran, still works. */
var gt_widgets_before = document.gtwidgets || {};

window.gtRegisterWidget = function (name, initializer) {
    document.gtwidgets[name] = initializer;
};

document.gtwidgets = {
    ImageRecordInput: function (instance) {
        instance.each(function (i, e) {
            getMediaRecord(e, 'photo');
        });
    },
    VideoRecordInput: function (instance) {
        instance.each(function (i, e) {
            getMediaRecord(e, 'video');
        });
    },
    AudioRecordInput: function (instance) {
        instance.each(function (i, e) {
            getMediaRecord(e, 'audio');
        });
    },
    VoiceDictation: function (instance) {
        instance.each(function (i, e) {
            getVoiceDictation(e);
        });
    },
    Select: function (instance) {
        instance.each(function (i, e) {
            let s2instance = $(e);
            let contexts2 = {};
            extract_select2_context(contexts2, s2instance);
            s2instance.select2(contexts2);
        });
    },
    SelectMultiple: function (instance) {
        instance.each(function (i, e) {
            let s2instance = $(e);
            let contexts2 = {};
            extract_select2_context(contexts2, s2instance);
            s2instance.select2(contexts2);
        });
    },
    TreeSelect: function (instance) {

        instance.each(function (i, e) {
            let s2instance = $(e);
            let contexts2 = {templateResult: decore_select2};
            extract_select2_context(contexts2, s2instance);
            s2instance.select2(contexts2);
        });
    },
    TreeSelectMultiple: function (instance) {
        instance.each(function (i, e) {
            let s2instance = $(e);
            let contexts2 = {templateResult: decore_select2};
            extract_select2_context(contexts2, s2instance);
            s2instance.select2(contexts2);
        });
    },
    // CheckboxInput, NullBooleanSelect, RadioVerticalSelect and
    // RadioHorizontalSelect have no initialiser: the .gt-check class their
    // widgets stamp is drawn by gentelella/css/checks.css alone.
    //
    // They are widgets all the same, and their `data-widget` attribute has to
    // be on the element: it is how a widget is identified, how this registry
    // dispatches, and what the code that reacts to a widget's events -- showing
    // and hiding related sections, the delete checkbox of the upload widgets --
    // looks for.
    YesNoInput: function (instance) {
        instance.each(function (index, element) {
            showHideRelatedFormFields($(element));
        });
    },
    DateRangeInput: function (instance) {
        format = instance.attr('data-format')
        instance.each((i, element) => {
            $(element).daterangepicker(load_date_range(instance), (from_date, to_date) => {
                $(element).val(from_date.format(format) + ' - ' + to_date.format(format));
            });
        });
    },

    GridSlider: function (instance) {
        instance.ionRangeSlider(grid_slider(instance));
    },
    DateGridSlider: function (instance) {
        date_grid_slider(instance);
    },
    SingleGridSlider: function (instance) {
        instance.ionRangeSlider(grid_slider_single(instance));
    },
    DateRangeInputCustom: function (instance) {
        instance.daterangepicker(load_date_range_custom(instance));
    },
    DateRangeTimeInput: function (instance) {
        instance.daterangepicker(load_datetime_range(instance));
    },
    DateTimeInput: function (instance) {
        instance.datetimepicker({
            format: instance.data('format'),
            sideBySide: true, icons: {
                time: "fa fa-clock-o",
                up: "fa fa-arrow-up",
                down: "fa fa-arrow-down"
            }
        });// "YYYY-MM-DD HH:mm"
    },
    TimeInput: function (instance) {
        instance.datetimepicker({
            format: instance.data('format'),
            sideBySide: true, icons: {
                time: "fa fa-clock-o",
                up: "fa fa-arrow-up",
                down: "fa fa-arrow-down"
            }
        }); // 'HH:mm'
    },
    DateInput: function (instance) {
        instance.datetimepicker({format: instance.data('format')}); //"DD/MM/YYYY"
    },
    Textarea: function (instance) {
        autosize(instance);
        instance.each(function (i, e) {
            if ($(e).attr('maxlength') != undefined) {
                $(e).maxlength({alwaysShow: true, warningClass: 'badge text-bg-success'});
            }
        });
    },
    PhoneNumberMaskInput: function (instance) {
        instance.inputmask({"mask": "(999)9999-9999"});
    },
    PhoneNumberTwoDigitMaskInput: function (instance) {
        instance.inputmask({"mask": "(99)9999-9999"});
    },
    PhoneNumberFourDigitMaskInput: function (instance) {
        instance.inputmask({"mask": "(9999)9999-9999"});
    },
    DateMaskInput: function (instance) {
        instance.inputmask("99/99/9999", {"placeholder": "dd/mm/yyyy"});
    },
    DateTimeMaskInput: function (instance) {
        instance.inputmask("99/99/9999 99:99", {
            "placeholder": "dd/mm/yyyy HH:mm",
            format: "YYYY-MM-DD HH:mm"
        });
    },
    EmailMaskInput: function (instance) {
        instance.inputmask({
            regex: "[a-zA-Z0-9._%-]+@[a-zA-Z0-9-]+(\.[a-zA-Z]+)+",
            greedy: false,
            onBeforePaste: function (pastedValue, opts) {
                pastedValue = pastedValue.toLowerCase();
                return pastedValue.replace("mailto:", "");
            },
            definitions: {
                '*': {
                    validator: "[0-9A-Za-z!#$%&'*+/=?^_`{|}~\-]",
                    casing: "lower"
                }
            }
        });
    },
    SelectWithAdd: function (instance) {
        instance.addselectwidget();
        instance.each(function (i, e) {
            let contexts2 = {};
            let s2instance = $(e);
            extract_select2_context(contexts2, s2instance);
            s2instance.select2(contexts2);
        });
    },
    SelectMultipleAdd: function (instance) {
        instance.addselectwidget();
        instance.each(function (i, e) {
            let contexts2 = {};
            let s2instance = $(e);
            extract_select2_context(contexts2, s2instance);
            s2instance.select2(contexts2);
        });
    },
    TreeSelectMultipleWithAdd: function (instance) {
        instance.addselectwidget();
        instance.select2({templateResult: decore_select2});
        instance.each(function (i, e) {
            let s2instance = $(e);
            let contexts2 = {templateResult: decore_select2};
            extract_select2_context(contexts2, s2instance);
            s2instance.select2(contexts2);
        });
    },
    TreeSelectWithAdd: function (instance) {
        instance.addselectwidget();
        instance.each(function (i, e) {
            let s2instance = $(e);
            let contexts2 = {templateResult: decore_select2};
            extract_select2_context(contexts2, s2instance);
            s2instance.select2(contexts2);
        });
    },
    FileInput: function (instance) {
        instance.fileuploadwidget();
    },
    FileChunkedUpload: function (instance) {
        instance.fileuploadwidget();
    },
    GTAutocompleteSelect: function (instance) {
        build_select2_init(instance);
    },
    SerialNumberMaskInput: function (instance) {
        instance.inputmask({"mask": "9999-9999-9999-9999-999"});
    },
    TaxIDMaskInput: function (instance) {
        instance.inputmask({"mask": "99-99999999"});
    },
    CreditCardMaskInput: function (instance) {
        instance.inputmask({"mask": "9999-9999-9999-9999"});
    },
    NumberKnobInput: function (instance) {
        instance.gt_knob();
    },
    TextareaWysiwyg: function (instance) {
        $(instance).removeAttr('required');
        gentelella_tinymce_init(instance, gentelella_tinymce_config(instance));
    },

    EditorTinymce: function (instance) {
        $(instance).removeAttr('required');
        gentelella_tinymce_init(instance, gentelella_tinymce_config(instance));
    },

    VoiceEditorTinymce: function (instance) {
        instance.each(function (i, e) {
            build_voice_editor_tinymce($(e));
        });
    },

    TaggingInput: function (instance) {
        build_tagginginput(instance);
    },
    EmailTaggingInput: function (instance) {
        build_tagging_email(instance);
    },
    DJGraph: function (instance) {
        instance.gentelella_chart();
    },
    DJMap: function (instance) {
        instance.gentelella_map();
    },
    MapPointInput: function (instance) {
        build_map_point(instance);
    },
    UrlTimeLineInput: function (instance) {
        build_timeline(instance);
    },

    CalendarInput: function (instance) {
        build_calendar(instance);
    },
    GigaPixelStoryMapInput: function (instance) {
        build_gigapixel_storymap(instance);
    },
    MapBasedStoryMapInput: function (instance) {
        build_mapbased_storymap(instance);
    },
    UrlStoryLineInput: function (instance) {
        build_storyline(instance)
    },
    RemoteAutocompleteEmailTagifyWidget: function(instance){
        build_remote_tagify_email(instance)

    },
    DigitalSignatureInput: function (instance) {
        // instancia del dom = e
        instance.each(function (i, e) {
            build_digital_signature(e);
        });
    },
    FirmadorCORS: function (instance){
        instance.each(function (i, e) {
            build_cors_headers(e);
        });
    },
    PDFViewerWidget: function (instance) {
        instance.pdfviewerwidget();
    },
    FilteredSelectMultiple: function (instance) {
        build_filtered_select_multiple(instance);
    },
    // djgentelella.datasources (base/gt_facets.js)
    GTFacets: function (instance) {
        instance.each(function (i, e) { e.gtwidget = new GTFacets(e); });
    },
    GTFacetChips: function (instance) {
        instance.each(function (i, e) { e.gtwidget = new GTFacetChips(e); });
    },
    GTDataSourceExport: function (instance) {
        instance.each(function (i, e) { e.gtwidget = new GTDataSourceExport(e); });
    },
    // djgentelella.lov (base/lovselect.js)
    FileViewer: function (instance) {
        // pdf.js is a module: it runs after this script.
        if (typeof pdfjsLib === 'undefined') {
            window.addEventListener('load', function () { instance.pdfviewerwidget(); });
        } else {
            instance.pdfviewerwidget();
        }
    },
    LOVSelect: function (instance) {
        gt_lov_select(instance);
    },
    LOVSelectMultiple: function (instance) {
        gt_lov_select(instance);
    },
    StarRatingInput: function (instance) {
        gt_star_rating(instance);
    },
    RangeInput: function (instance) {
        gt_range_input(instance);
    },
    ComboboxInput: function (instance) {
        gt_combobox(instance);
    },
    QRCodeInput: function (instance) {
        gt_qrcode_input(instance);
    },
    QRCodeView: function (instance) {
        gt_qrcode_view(instance);
    },
    GeocodedAddressInput: function (instance) {
        gt_geocoded_address(instance);
    },
    MarkdownInput: function (instance) {
        gt_markdown_input(instance);
    },
    ImageCropInput: function (instance) {
        gt_image_crop(instance);
    },
    LOVPopupSelect: function (instance) {
        gt_lov_popup(instance);
    },

}

Object.assign(document.gtwidgets, gt_widgets_before);

/* The initializer a widget of a project subclass registered under its own
   class name: data-widget is the name of its djgentelella base (the javascript
   it inherits), data-widget-class its class name. A project that registered
   that class name in document.gtwidgets gets its own javascript; null when
   nothing did. */
function gt_own_widget(element) {
    var own = element.getAttribute('data-widget-class');
    if (own && own !== element.getAttribute('data-widget')
            && Object.prototype.hasOwnProperty.call(document.gtwidgets, own)) {
        return own;
    }
    return null;
}

function gt_find_initialize(instance) {
    var widgets = Object.keys(document.gtwidgets);
    widgets.forEach((widgetname) => {
        var elems = instance.find('[data-widget="' + widgetname + '"]')
            .filter(function () { return gt_own_widget(this) === null; })
            .add(instance.find('[data-widget-class="' + widgetname + '"]')
                .filter(function () { return gt_own_widget(this) === widgetname; }));
        if (elems.length > 0) {
            document.gtwidgets[widgetname](elems);
        }
    });
    let textautocomplete = '[data-widget="AutocompleteSelectMultiple"],[data-widget="AutocompleteSelect"]';
    textautocomplete += ',[data-widget="AutocompleteSelectMultipleImage"],[data-widget="AutocompleteSelectImage"]';
    var autocomplete = instance.find(textautocomplete)
        .filter(function () { return gt_own_widget(this) === null; });
    if (autocomplete.length > 0) {
        document.gtwidgets['GTAutocompleteSelect'](autocomplete);
    }
    // Friconix scans only once, on page load. Anything built after that -- this
    // subtree included -- keeps its icons as empty <i> without a rescan.
    if (typeof gt_friconix_refresh === 'function') {
        gt_friconix_refresh();
    }
    // Dynamic actions go last: their rules read the widgets booted above.
    if (typeof gt_dynamic_initialize === 'function') {
        gt_dynamic_initialize(instance);
    }
}
function gt_find_initialize_from_dom(instance) {
    gt_find_initialize($(instance));
}

$(document).ready(function () {
    $(".formset").each(function (index, elem) {
        document.formset.push(gtformSetManager($(elem)));
    });

});
