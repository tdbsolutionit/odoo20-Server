"""SolidWorks customizations for CAD properties and PLM dialogs."""

import ast
import json
import re

from plmintegration.Integrations.Cad.SolidWorks.settings import IntegrationSetting
from plmintegration.utils import S_OK


COMPONENT_PROPERTY_NAMES = {
    'COMPNAME': 'PartNo',
    'COMPPROG': 'Revision',
    'COMPDES': 'Description',
    'COMPMAT': 'Material',
    'COMPTSUP': 'Finish',
    'COMPPESO': 'Weight',
}


def preserve_material_link(integration, model, property_name, value, property_type, configuration):
    manager = model.Extension.CustomPropertyManager(configuration)
    names = manager.GetNames() or ()
    for name in (property_name, 'COMPMAT'):
        if name not in names:
            continue
        expression = integration._getProp(manager, name)
        if expression and expression.lstrip('"').startswith('SW-Material@'):
            return expression
        if name == property_name:
            break
    return value


def component_display_name(field_name, component_properties):
    return {'Component Name': component_properties[field_name] or ''}


class CommentSettings(IntegrationSetting):
    def __init__(self):
        super(CommentSettings, self).__init__(None)
        self.DOCUMENT_CONVERTION['desc_modify'] = 'PLM_CHANGE_REASON'
        self.DOCUMENT_TYPES['desc_modify'] = 'text'
        for field, name in self.COMPONENT_CONVERTION.items():
            if name in COMPONENT_PROPERTY_NAMES:
                self.COMPONENT_CONVERTION[field] = COMPONENT_PROPERTY_NAMES[name]
        self.PROPERTY_HOOK['Material'] = preserve_material_link
        # Write functions populate CAD properties without adding a reverse mapping.
        self.COMPONENT_FUNCTIONS['name'] = component_display_name


def integrationSettings():
    return {'solidworks': CommentSettings}


def solidworksIntegrationHook_getCommonProps(self, model, configName='', toSkip=None):
    settings = self.templateSettings
    for old_name, new_name in COMPONENT_PROPERTY_NAMES.items():
        if new_name in settings.INVERT_COMPONENT_CONVERTION:
            settings.allCadPropNames[old_name] = settings.INVERT_COMPONENT_CONVERTION[new_name]
    properties = type(self).getCommonProps(self, model, configName, toSkip or [])
    # The connector probes Material for its write hook even on legacy parts.
    if 'COMPMAT' in properties and properties.get('Material') == '':
        if 'Material' not in (model.GetCustomInfoNames2(configName) or ()):
            properties.pop('Material', None)
    for old_name, new_name in COMPONENT_PROPERTY_NAMES.items():
        if old_name in properties and new_name not in properties:
            properties[new_name] = properties[old_name]
    return properties


def hookEditDocComment(clerk):
    _, document, _ = json.loads(clerk.application.ReadPropertiesNew(
        False, False, clerk.writePropsInDocumentTab))
    previous = document.get('desc_modify') or ''
    comment = clerk.interface.editSingleText(previous)
    if comment is not None and comment != previous:
        clerk.writePropertiesNew(
            {}, {'desc_modify': comment}, {}, {}, {}, {},
            clerk.writePropsInDocumentTab, False, '', clerk.writeAllConfigurations)
    return S_OK


def clerckHook_checkAutoAssignDocName(self):
    # The native save reaches this point after checkout and before collecting
    # the CAD structure. Recheck the editor now that the file can be saved.
    if type(self).checkAutoAssignDocName(self):
        return True
    if self.activeEditor.lower() == 'solidworks' and self.application.HasToBeSaved():
        return not self.editorSave(rebuild=True)
    return False


def readable_checkin_warning(message):
    if not message.startswith('Unable to Check-In recursively'):
        return message

    error = re.search(
        r'warning -- UserError(?:\\+n|\r?\n)+(.+?)(?:\\+n|\r?\n)+'
        r"""\\*['"],\s*None,""",
        message, re.DOTALL,
    )
    if not error:
        return message

    text = error.group(1)
    if isinstance(text, bytes):
        text = text.decode('utf-8', 'replace')
    text = re.sub(
        r'\\+(?:u([0-9a-fA-F]{4})|x([0-9a-fA-F]{2}))',
        lambda match: unichr(int(match.group(1) or match.group(2), 16)),
        text,
    )
    text = re.sub(r'\\+n', '\n', text)
    return re.sub(r"""\\+(['"])""", r'\1', text).strip() or message


def interfaceHook_showWarning(self, message, autoCloseMilliseconds=0, force_more_form=False):
    return type(self).showWarning(
        self, readable_checkin_warning(message), autoCloseMilliseconds, force_more_form)


def readable_checkout_prompt(value, suffix, separator):
    if not value.endswith(suffix):
        return value
    try:
        text = ast.literal_eval(value[:-len(suffix)].rstrip())
    except (SyntaxError, TypeError, ValueError):
        return value
    if not isinstance(text, type(u'')):
        return value
    return text + separator + suffix


def interfaceHook_askYesNo(self, *args, **kwargs):
    message = kwargs.get('message', '')
    question = 'would you like to send a check-in request ?'
    if message.endswith(question):
        kwargs['message'] = readable_checkout_prompt(message, question, '\n\n')
        if kwargs.get('title'):
            kwargs['title'] = readable_checkout_prompt(kwargs['title'], 'Attention !!', ' ')
    return type(self).askYesNo(self, *args, **kwargs)
