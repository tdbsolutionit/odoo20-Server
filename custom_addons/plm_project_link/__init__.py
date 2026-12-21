from . import models
from . import wizard


def uninstall_hook(env):
    env.ref('plm.plm_document_follows_its_node_read').domain = (
        "['|', ('is_plm', '=', False), ('res_access_read', '=', True)]"
    )
    env.ref('plm.plm_document_level_read').domain = (
        "[] if user.has_group('plm.group_plm_view_user') else [('is_plm', '=', False)]"
    )
