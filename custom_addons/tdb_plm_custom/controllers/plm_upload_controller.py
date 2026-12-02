# -*- coding: utf-8 -*-
# Copyright 2026 TDB Solution Co., Ltd.
"""
Controller kế thừa và mở rộng OdooPLM UploadDocument:
- Ép Cookie Session ID (Max-Age) thành đúng 180 ngày (15,552,000s).
- Lưu thông tin máy trạm CAD vào model plm.desktop.token.
- Tự động chặn và từ chối kết nối (403/401) nếu máy trạm CAD đã bị thu hồi quyền từ xa.
"""
import base64
import io
import logging
import mimetypes
import os
import urllib.parse
import zipfile
from collections import deque
from odoo.http import route, request, Response
from odoo.addons.plm.controllers.main import UploadDocument

_logger = logging.getLogger(__name__)

MAX_AGE_180_DAYS = 180 * 24 * 3600  # 15,552,000 giây (180 ngày)


class TdbPlmUploadDocument(UploadDocument):

    @route(
        "/plm_document_upload/login",
        type="http",
        auth="none",
        methods=["POST"],
        csrf=False,
    )
    def login(self, login, password, db=None, **kw):
        """Kế thừa và mở rộng Controller gốc: Kiểm tra thu hồi, ép Session 180 ngày và ghi nhận Token thiết bị."""
        # 1. Thu thập thông tin máy trạm CAD (IP, Tên máy, UUID, Phiên bản)
        client_ip = request.httprequest.headers.get('X-Forwarded-For') or request.httprequest.remote_addr or '127.0.0.1'
        if client_ip and ',' in client_ip:
            client_ip = client_ip.split(',')[0].strip()

        machine_name = kw.get('hostname') or kw.get('host_name') or kw.get('machine_name') or request.httprequest.headers.get('X-Machine-Name')
        if not machine_name:
            machine_name = f"CAD WS ({client_ip})"

        machine_uuid = kw.get('machine_uuid') or request.httprequest.headers.get('X-Machine-UUID') or f"WS_{machine_name}"
        cad_version = kw.get('cad_version') or request.httprequest.headers.get('X-CAD-Version') or 'SolidWorks 2022'

        # 2. Kiểm tra xem thiết bị CAD này hoặc User này đã bị Quản trị viên THU HỒI chưa
        try:
            if 'plm.desktop.token' in request.env.registry:
                token_model = request.env['plm.desktop.token'].sudo()
                tokens = token_model.search([('user_id.login', '=', login)], order='id desc')
                if tokens:
                    if any(t.is_revoked for t in tokens):
                        _logger.warning(
                            f">>> [TDB PLM] CHẶN ĐĂNG NHẬP: Máy trạm '{machine_name}' (IP: {client_ip}) "
                            f"của tài khoản '{login}' ĐÃ BỊ THU HỒI quyền truy cập bởi Quản trị viên."
                        )
                        return Response(
                            response="CAD Workstation access has been REVOKED by Administrator. Please contact Admin to restore access.",
                            status=403,
                        )
        except Exception as e:
            _logger.debug(f"[TDB PLM] Lỗi kiểm tra revoked token trước login: {e}")

        # 3. Gọi phương thức login gốc của UploadDocument để Odoo Core xác thực tài khoản
        res = super().login(login, password, db=db)

        # Nếu đăng nhập không thành công
        if res.status_code != 200 or not getattr(request, 'session', None) or not request.session.uid:
            return res

        sid = request.session.sid

        # 4. Lưu/cập nhật bản ghi trong Model 'plm.desktop.token'
        try:
            token_model = request.env['plm.desktop.token'].sudo()
            token = token_model.register_session_token(
                user_id=request.session.uid,
                session_id=sid,
                machine_uuid=machine_uuid,
                machine_name=machine_name,
                client_ip=client_ip,
                cad_version=cad_version,
            )

            if not token:
                # Nếu thiết bị đang bị thu hồi bởi Quản trị viên
                request.session.clear()
                return Response(
                    response="CAD Workstation access has been REVOKED by Administrator. Please contact Admin to restore access.",
                    status=403,
                )

            # 5. Ép thời hạn sống của Cookie phiên làm việc (Session ID) thành đúng 180 ngày (15,552,000s)
            res.set_cookie(
                'session_id',
                sid,
                max_age=MAX_AGE_180_DAYS,
                httponly=True,
                samesite='Lax',
            )
            if hasattr(request, 'future_response') and request.future_response:
                request.future_response.set_cookie(
                    'session_id',
                    sid,
                    max_age=MAX_AGE_180_DAYS,
                    httponly=True,
                    samesite='Lax',
                )

            _logger.info(
                f">>> [TDB PLM] Đã cấp Session 180 ngày cho User ID {request.session.uid} "
                f"trên máy trạm '{machine_name}' (IP: {client_ip}, Session: {sid[:10]}...)"
            )
        except Exception as e:
            _logger.error(f"[TDB PLM] Không thể lưu plm.desktop.token: {e}")

        return res

    @route(
        "/plm_document_upload/upload",
        type="http",
        auth="user",
        methods=["POST"],
        csrf=False,
    )
    def upload(self, mod_file=None, doc_id=False, filename="", **kw):
        """Kế thừa Upload: Kiểm tra thu hồi/hết hạn và cập nhật tên máy thực tế nếu SolidWorks truyền hostname."""
        if getattr(request, 'session', None) and request.session.uid:
            try:
                from odoo import fields
                token_model = request.env['plm.desktop.token'].sudo()
                tokens = token_model.search([('user_id', '=', request.session.uid)], order='id desc')

                if tokens:
                    if any(t.is_revoked for t in tokens):
                        return Response("CAD Workstation access has been REVOKED by Administrator.", status=403)

                    now = fields.Datetime.now()
                    active_tokens = [t for t in tokens if (not t.is_revoked) and t.expires_at and (t.expires_at > now)]
                    if not active_tokens:
                        return Response("CAD 180-day Session has EXPIRED. Please use 'Execute New Login' from SolidWorks to renew.", status=403)

                    hostname = kw.get('hostname')
                    client_ip = request.httprequest.headers.get('X-Forwarded-For') or request.httprequest.remote_addr or '127.0.0.1'
                    if client_ip and ',' in client_ip:
                        client_ip = client_ip.split(',')[0].strip()
                    if hostname and (tokens[0].machine_name.startswith("CAD-WS") or tokens[0].machine_name.startswith("CAD WS")):
                        tokens[0].write({'machine_name': f"{hostname} ({client_ip})"})
            except Exception as e:
                _logger.debug(f"[TDB PLM] Không thể kiểm tra token/cập nhật tên máy trong upload: {e}")

        return super().upload(mod_file=mod_file, doc_id=doc_id, filename=filename, **kw)

    @route(
        "/plm/history/download/<int:history_id>",
        type="http",
        auth="user",
        methods=["GET"],
        csrf=False,
    )
    def download_history_file(self, history_id, **kw):
        """Tải file snapshot lịch sử phiên bản với tên tệp và phần mở rộng CAD chuẩn (chống tự động đổi đuôi sang .bin)."""
        history = request.env['plm.document.history'].browse(history_id).exists()
        if not history or not history.has_access('read') or not history.document_id.has_access('read'):
            return request.not_found()
        history = history.sudo()
        if history.event_type != 'snapshot':
            return request.not_found()

        raw_bytes = history.get_raw_data()

        # 1. Nếu chưa tìm thấy, mở rộng tìm kiếm qua các phiên bản snapshot khác cùng tài liệu
        if not raw_bytes and history.document_id:
            other_histories = request.env['plm.document.history'].sudo().search([
                ('document_id', '=', history.document_id.id),
                ('event_type', '=', 'snapshot'),
                ('id', '!=', history.id)
            ], order='version_number desc, id desc')
            for oh in other_histories:
                raw_bytes = oh.get_raw_data()
                if raw_bytes:
                    break

        # 2. Nếu vẫn chưa tìm thấy, tìm trong các attachment có mã hoặc tên tệp tương đồng
        if not raw_bytes:
            search_name = history.file_name or (history.document_id and (history.document_id.name or history.document_id.engineering_code))
            if search_name:
                base_code = search_name.split('.')[0].split('/')[0]
                matching_atts = request.env['ir.attachment'].sudo().search([
                    '|',
                    ('name', 'ilike', base_code),
                    ('engineering_code', 'ilike', base_code),
                    ('file_size', '>', 0),
                ], limit=5)
                for matt in matching_atts:
                    raw_bytes = history._read_attachment_bytes(matt)
                    if raw_bytes:
                        break

        if not raw_bytes:
            doc_name = history.file_name or (history.document_id and history.document_id.name) or str(history_id)
            msg = (
                f"Tài liệu '{doc_name}' chưa có nội dung tệp CAD vật lý được lưu trữ trên máy chủ Odoo "
                f"(Dung lượng hiện tại: {history.file_size or 0} bytes). "
                f"Vui lòng thực hiện Check-in tệp từ máy trạm SolidWorks CAD để cập nhật dữ liệu bản vẽ."
            )
            return Response(msg, status=404, headers={'Content-Type': 'text/plain; charset=utf-8'})

        # Tự động lưu bù dữ liệu vào bản ghi lịch sử để các lần tải sau diễn ra tức thì
        if not history.datas and raw_bytes:
            try:
                history.with_context(skip_immutability=True).write({
                    'datas': base64.b64encode(raw_bytes).decode()
                })
            except Exception:
                pass

        filename = history.get_clean_filename()
        safe_filename = os.path.basename(filename).replace('"', '_').replace('\r', '').replace('\n', '')

        # Bước 1: Kiểm tra tài liệu có phải Assembly chứa chi tiết con 3D không (chỉ xét HiTree / RfTree, loại bỏ LyTree)
        root_doc = history.document_id
        child_rels = root_doc.child_relation_ids.filtered(
            lambda r: r.link_kind in ('HiTree', 'RfTree') and r.child_id and r.child_id.id != root_doc.id
        ) if root_doc else False

        # Trường hợp 1: Tài liệu đơn (Part lẻ / Bản vẽ 2D không có chi tiết con) -> Tải đơn file gốc
        if not child_rels:
            mimetype = mimetypes.guess_type(safe_filename)[0] or 'application/octet-stream'
            quoted_filename = urllib.parse.quote(safe_filename)

            headers = [
                ('Content-Type', mimetype),
                ('Content-Disposition', f'attachment; filename="{safe_filename}"; filename*=UTF-8\'\'{quoted_filename}'),
                ('Content-Length', str(len(raw_bytes))),
                ('Cache-Control', 'no-cache, no-store, must-revalidate'),
                ('Pragma', 'no-cache'),
                ('Expires', '0'),
            ]
            return Response(raw_bytes, headers=headers)

        # Trường hợp 2: Assembly có chứa chi tiết con -> Đóng gói phẳng toàn bộ cây cấu trúc thành 1 tệp .zip
        descendant_docs = self._collect_descendant_docs(root_doc)
        zip_buffer = io.BytesIO()
        seen_names = {safe_filename}

        with zipfile.ZipFile(zip_buffer, mode='w', compression=zipfile.ZIP_DEFLATED) as zf:
            # Ghi Assembly cha (phiên bản history đang chọn) vào thư mục gốc ZIP
            zf.writestr(safe_filename, raw_bytes)

            # Ghi lần lượt từng Part con / Sub-Assembly đệ quy
            for child_doc in descendant_docs:
                try:
                    child_bytes, child_name = self._get_child_doc_bytes_and_name(history, child_doc)
                    if not child_bytes:
                        _logger.warning(
                            f"[TDB PLM] Bỏ qua chi tiết con '{child_doc.name or child_doc.id}' khi đóng gói ZIP vì không có dữ liệu nhị phân."
                        )
                        continue
                    unique_name = self._dedupe_zip_filename(child_name, seen_names)
                    zf.writestr(unique_name, child_bytes)
                except Exception as child_err:
                    _logger.warning(f"[TDB PLM] Lỗi đọc chi tiết con ID {child_doc.id} khi đóng gói ZIP: {child_err}")

        zip_bytes = zip_buffer.getvalue()
        base_stem = os.path.splitext(safe_filename)[0] or f"assembly_{history.id}"
        ver_suffix = (history.version or f"v{history.version_number or 1}").strip().replace(' ', '_')
        zip_filename = f"{base_stem}_{ver_suffix}.zip".replace('"', '_').replace('\r', '').replace('\n', '')
        quoted_zip_name = urllib.parse.quote(zip_filename)

        headers = [
            ('Content-Type', 'application/zip'),
            ('Content-Disposition', f'attachment; filename="{zip_filename}"; filename*=UTF-8\'\'{quoted_zip_name}'),
            ('Content-Length', str(len(zip_bytes))),
            ('Cache-Control', 'no-cache, no-store, must-revalidate'),
            ('Pragma', 'no-cache'),
            ('Expires', '0'),
        ]
        return Response(zip_bytes, headers=headers)

    def _collect_descendant_docs(self, root_doc):
        """Duyệt BFS đệ quy qua child_relation_ids (HiTree, RfTree) để thu thập tất cả Part con và Sub-Assembly con."""
        visited_ids = {root_doc.id}
        descendants = []
        queue = deque([root_doc])

        while queue:
            current_doc = queue.popleft()
            rels = current_doc.child_relation_ids.filtered(
                lambda r: r.link_kind in ('HiTree', 'RfTree') and r.child_id
            )
            for rel in rels:
                child = rel.child_id
                if child.id not in visited_ids:
                    visited_ids.add(child.id)
                    descendants.append(child)
                    queue.append(child)
        return descendants

    def _get_child_doc_bytes_and_name(self, history, child_doc):
        """Lấy dữ liệu nhị phân và tên file CAD chuẩn của chi tiết con (có fallback sang snapshot lịch sử mới nhất)."""
        child_bytes = history._read_attachment_bytes(child_doc)
        if not child_bytes:
            snap_model = request.env['plm.document.history'].sudo()
            snaps = snap_model.search(
                [('document_id', '=', child_doc.id), ('event_type', '=', 'snapshot')],
                order='version_number desc, id desc',
            )
            for snap in snaps:
                child_bytes = snap.get_raw_data()
                if child_bytes:
                    break

        raw_name = (child_doc.name or '').strip()
        if not raw_name:
            code = child_doc.engineering_code or f"part_{child_doc.id}"
            raw_name = f"{code}.SLDPRT"
        safe_child_name = os.path.basename(raw_name).replace('"', '_').replace('\r', '').replace('\n', '')
        return child_bytes, safe_child_name

    def _dedupe_zip_filename(self, filename, seen_names):
        """Đảm bảo tên file ghi vào thư mục gốc của ZIP không bị trùng lặp."""
        if filename not in seen_names:
            seen_names.add(filename)
            return filename
        stem, ext = os.path.splitext(filename)
        idx = 1
        while True:
            candidate = f"{stem}_{idx}{ext}"
            if candidate not in seen_names:
                seen_names.add(candidate)
                return candidate
            idx += 1

    @route(
        "/plm/ir_attachment_printout/<int:id>",
        type="http",
        auth="user",
        methods=["GET"],
        csrf=False,
    )
    def get_printout(self, id, **kw):
        """Kế thừa endpoint xuất PDF kỹ thuật của OdooPLM:
        - Cho phép tải và xem inline trực tiếp trên trình duyệt Web mà không bị chặn token CAD.
        - Hỗ trợ xem trực tiếp trong modal iframe (inline) hoặc tải về máy (?download=1).
        - Fallback an toàn: Nếu report watermark của Omnia gặp sự cố, tự động trả về tệp PDF kỹ thuật gốc mà không bị lỗi 404/500.
        """
        try:
            attachment = request.env["ir.attachment"].browse(id)
            if not attachment.exists():
                return Response("Tài liệu không tồn tại trên hệ thống.", status=404, headers={'Content-Type': 'text/plain; charset=utf-8'})

            raw_pdf = False
            if attachment.printout:
                import base64
                # 1. Thử render watermark chuẩn qua Omnia PLM
                try:
                    rep = request.env["report.plm.ir_attachment_pdf"]
                    print_out_data = rep._render_qweb_pdf(attachment)
                    if print_out_data and print_out_data[0]:
                        raw_pdf = print_out_data[0]
                except Exception as ex:
                    _logger.warning(f"[TDB PLM] Không thể watermark PDF bằng report.plm.ir_attachment_pdf: {ex}. Sử dụng PDF gốc.")

                # 2. Fallback: Lấy trực tiếp dữ liệu binary PDF gốc
                if not raw_pdf:
                    val = attachment.printout
                    try:
                        raw = bytes(val)
                        if raw.startswith(b'%PDF'):
                            raw_pdf = raw
                        else:
                            raw_pdf = base64.b64decode(raw)
                    except Exception:
                        try:
                            raw_pdf = base64.b64decode(val)
                        except Exception:
                            raw_pdf = bytes(val)

            elif attachment.raw and (attachment.name or '').lower().endswith('.pdf'):
                raw_pdf = bytes(attachment.raw)
            elif attachment.datas and (attachment.name or '').lower().endswith('.pdf'):
                import base64
                try:
                    raw_pdf = base64.b64decode(attachment.datas)
                except Exception:
                    pass

            if raw_pdf:
                code = attachment.engineering_code or attachment.name or str(attachment.id)
                rev = attachment.engineering_revision or 0
                filename = f"{code}_{rev}.pdf" if not code.lower().endswith('.pdf') else code
                quoted_filename = urllib.parse.quote(filename)
                is_download = kw.get('download') in ('1', 'true', True)
                disposition = f'attachment; filename="{filename}"; filename*=UTF-8\'\'{quoted_filename}' if is_download else f'inline; filename="{filename}"; filename*=UTF-8\'\'{quoted_filename}'
                headers = [
                    ("Content-Type", "application/pdf"),
                    ("Content-Length", str(len(raw_pdf))),
                    ("Content-Disposition", disposition),
                    ("X-Frame-Options", "SAMEORIGIN"),
                ]
                return request.make_response(raw_pdf, headers)
            else:
                return Response(
                    f"Tài liệu '{attachment.name or id}' chưa có bản in PDF kỹ thuật (printout) được tải lên từ SolidWorks.",
                    status=404,
                    headers={'Content-Type': 'text/plain; charset=utf-8'}
                )
        except Exception as ex:
            _logger.error(f"[TDB PLM] Lỗi khi xử lý get_printout id={id}: {ex}")
            return Response(f"Lỗi khi xử lý tệp PDF: {ex}", status=500, headers={'Content-Type': 'text/plain; charset=utf-8'})
