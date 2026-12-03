import { PreviewRecordField } from "@dms/js/fields/preview_binary/preview_record.esm";
import { useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";

patch(PreviewRecordField, { template: "tdb_dms_custom.FilePreviewField" });

patch(PreviewRecordField.prototype, {
    setup() {
        super.setup(...arguments);
        this.dmsOrm = useService("orm");
        this.dmsAction = useService("action");
    },

    get canPreviewDmsFile() {
        const { record, name } = this.props;
        return record.resModel === "dms.file" && record.resId && !record.dirty && Boolean(record.data[name]);
    },

    async onFilePreview() {
        if (!this.canPreviewDmsFile) {
            return;
        }
        const action = await this.dmsOrm.call("dms.file", "action_preview_file", [[this.props.record.resId]]);
        await this.dmsAction.doAction(action);
    },
});
