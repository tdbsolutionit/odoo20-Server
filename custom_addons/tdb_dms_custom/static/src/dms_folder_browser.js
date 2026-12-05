import { Component, onWillStart, proxy, t, useProps } from "@odoo/owl";
import { FileKanbanController } from "@dms/js/views/file_kanban_controller.esm";
import { FileKanbanRenderer } from "@dms/js/views/file_kanban_renderer.esm";
import { FileListController } from "@dms/js/views/file_list_controller.esm";
import { FileListRenderer } from "@dms/js/views/file_list_renderer.esm";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { useBus, useService } from "@web/core/utils/hooks";
import { render } from "@web/owl2/utils";
import { SearchModel } from "@web/search/search_model";

function isFolderBrowser(searchModel) {
    return searchModel?.globalContext?.tdb_dms_folder_browser
        && ["kanban", "list"].includes(searchModel.env.config.viewType);
}

function getDirectorySection(searchModel) {
    return searchModel.getSections(
        (section) => section.type === "category" && section.fieldName === "directory_id"
    )[0];
}

class NewFolderButton extends Component {
    static template = "tdb_dms_custom.NewFolderButton";
    props = useProps({});

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.searchModel = this.env.searchModel;
        this.state = proxy({ allowedDirectoryId: false, opening: false });
        onWillStart(() => this.updatePermission());
        useBus(this.searchModel, "update", () => this.updatePermission());
    }

    get directoryId() {
        return getDirectorySection(this.searchModel)?.activeValueId || false;
    }

    async updatePermission() {
        await this.searchModel.sectionsPromise;
        const directoryId = this.directoryId;
        if (directoryId === this.checkedDirectoryId) {
            return;
        }
        this.checkedDirectoryId = directoryId;
        this.state.allowedDirectoryId = false;
        const allowed = directoryId && await this.orm.call("dms.directory", "can_create_subfolder", [[directoryId]]);
        if (allowed && this.directoryId === directoryId) {
            this.state.allowedDirectoryId = directoryId;
        }
    }

    async openWizard() {
        const directoryId = this.directoryId;
        if (!directoryId || directoryId !== this.state.allowedDirectoryId || this.state.opening) {
            return;
        }
        this.state.opening = true;
        try {
            const action = await this.orm.call(
                "dms.directory", "action_open_create_subfolder_wizard", [[directoryId]], { from_files: true }
            );
            await this.action.doAction(action, {
                onClose: async (info) => {
                    if (info?.dms_subfolder_created) {
                        this.searchModel.searchPanelInfo.shouldReload = true;
                        await this.searchModel._notify();
                        await this.searchModel.sectionsPromise;
                    }
                },
            });
        } finally {
            this.state.opening = false;
        }
    }
}

for (const Controller of [FileKanbanController, FileListController]) {
    patch(Controller, { components: { ...Controller.components, TdbNewFolderButton: NewFolderButton } });
    patch(Controller.prototype, {
        get showTdbNewFolderButton() {
            const searchModel = this.env.searchModel;
            return isFolderBrowser(searchModel) && !searchModel.globalContext.tdb_dms_plm_projects;
        },
    });
}

class FolderBrowser extends Component {
    static template = "tdb_dms_custom.FolderBrowser";
    props = useProps({ searchModel: t.object(), columnCount: t.number().optional() });

    setup() {
        this.action = useService("action");
        useBus(this.props.searchModel, "update", async () => {
            await this.props.searchModel.sectionsPromise;
            render(this);
        });
    }

    get section() {
        return getDirectorySection(this.props.searchModel);
    }

    get folders() {
        const section = this.section;
        const selected = section?.values.get(section.activeValueId);
        const ids = selected?.childrenIds ?? section?.rootIds ?? [];
        return ids.filter(Boolean).map((id) => section.values.get(id));
    }

    get ancestors() {
        const section = this.section;
        const path = [];
        const visited = new Set();
        let id = section?.activeValueId;
        while (id && !visited.has(id)) {
            const folder = section.values.get(id);
            if (!folder) {
                break;
            }
            visited.add(id);
            path.push(folder);
            id = folder.parentId;
        }
        return path.reverse();
    }

    openFolder(id) {
        this.props.searchModel.toggleCategoryValue(this.section.id, id);
    }

    openFolderSettings(id) {
        const searchModel = this.props.searchModel;
        return this.action.doAction({
            type: "ir.actions.act_window",
            name: _t("Thông tin thư mục"),
            res_model: "dms.directory",
            res_id: id,
            views: [[false, "form"]],
            target: "new",
        }, {
            onClose: async () => {
                searchModel.searchPanelInfo.shouldReload = true;
                await searchModel._notify();
            },
        });
    }
}

patch(SearchModel.prototype, {
    _getCategoryDomain(excludedCategoryId) {
        const domain = super._getCategoryDomain(excludedCategoryId);
        if (isFolderBrowser(this)) {
            return domain.map(([field, operator, value]) =>
                [field, field === "directory_id" ? "=" : operator, value]
            );
        }
        return domain;
    },
});

for (const Renderer of [FileKanbanRenderer, FileListRenderer]) {
    patch(Renderer, { components: { ...Renderer.components, TdbFolderBrowser: FolderBrowser } });
    patch(Renderer.prototype, {
        get showTdbFolderBrowser() {
            return isFolderBrowser(this.env.searchModel);
        },
        get showNoContentHelper() {
            if (this.showTdbFolderBrowser) {
                const section = getDirectorySection(this.env.searchModel);
                const folder = section?.values.get(section.activeValueId);
                if ((folder?.childrenIds ?? section?.rootIds ?? []).some(Boolean)) {
                    return false;
                }
            }
            return super.showNoContentHelper;
        },
    });
}
