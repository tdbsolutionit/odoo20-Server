/** @odoo-module **/

import { registry } from "@web/core/registry";
import { x2ManyCommands } from "@web/core/orm_plugin";
import {
    Many2ManyTagsField,
    many2ManyTagsField,
} from "@web/views/fields/many2many_tags/many2many_tags_field";

class DirectoryViewerTags extends Many2ManyTagsField {
    setup() {
        super.setup();
        const updateForm = this.update;
        this.update = (users) => {
            if (!this.canUpdateViewersDirectly) {
                return updateForm(users);
            }
            const commands = (users || [])
                .filter((user) => !this.isSelected(user))
                .map(({ id }) => x2ManyCommands.link(id));
            return this.updateViewers(commands);
        };
    }

    get canUpdateViewersDirectly() {
        const { record, readonly } = this.props;
        return readonly && record.resId && record.data.can_manage_viewers &&
            !record.data.can_edit_viewers_inline;
    }

    get showM2OSelectionField() {
        return super.showM2OSelectionField || this.canUpdateViewersDirectly;
    }

    getTagProps(record) {
        const props = super.getTagProps(record);
        if (this.canUpdateViewersDirectly) {
            props.onDelete = () => this.updateViewers([x2ManyCommands.unlink(record.resId)]);
        }
        return props;
    }

    async updateViewers(commands) {
        if (commands.length) {
            const { record, name } = this.props;
            await this.orm.write(record.resModel, [record.resId], { [name]: commands });
            await record.load();
        }
    }
}

registry.category("fields").add("tdb_dms_viewer_tags", {
    ...many2ManyTagsField,
    component: DirectoryViewerTags,
    additionalClasses: ["o_field_many2many_tags"],
});
