import { Component, t, useProps } from "@odoo/owl";
import { FileKanbanRenderer } from "@dms/js/views/file_kanban_renderer.esm";
import { FileListRenderer } from "@dms/js/views/file_list_renderer.esm";
import { patch } from "@web/core/utils/patch";
import { useBus } from "@web/core/utils/hooks";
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

class FolderBrowser extends Component {
    static template = "tdb_dms_custom.FolderBrowser";
    props = useProps({ searchModel: t.object(), columnCount: t.number().optional() });

    setup() {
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
