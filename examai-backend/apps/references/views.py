"""Administrator API for the reference library: /api/v1/admin/references/ ..."""
from django.conf import settings
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.exceptions import Conflict, DomainError
from apps.core.jobs import dispatch
from apps.core.permissions import IsFullAdmin
from apps.core.services import log_admin_action
from apps.core.storage import get_storage
from apps.question_papers.validators import safe_filename

from . import indexing
from .lookup import library_docs
from .models import ReferenceSource
from .serializers import ReferenceCreateSerializer, ReferenceSourceSerializer, ReferenceUpdateSerializer
from .tasks import index_source_task


def _get(pk):
    try:
        return ReferenceSource.objects.get(pk=pk)
    except (ReferenceSource.DoesNotExist, ValueError, TypeError):
        raise NotFound("Reference source not found.")


def _queue(src):
    dispatch(index_source_task, str(src.pk), on_error=lambda: ReferenceSource.objects.filter(pk=src.pk, status="pending").update(status="failed", error="Could not start indexing."))


class ReferenceListCreateView(APIView):
    permission_classes = [IsFullAdmin]
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    throttle_classes = []

    @extend_schema(responses=ReferenceSourceSerializer(many=True), tags=["admin"])
    def get(self, request):
        return Response({"results": ReferenceSourceSerializer(ReferenceSource.objects.all(), many=True).data,
                         "priorities": [{"kind": k, "label": label, "priority": ReferenceSource.PRIORITY[k]} for k, label in ReferenceSource.Kind.choices]})

    @extend_schema(request=ReferenceCreateSerializer, responses=ReferenceSourceSerializer, tags=["admin"])
    def post(self, request):
        ser = ReferenceCreateSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        d = ser.validated_data
        f = d.get("file")
        src = ReferenceSource(title=d["title"].strip(), kind=d["kind"], subject=d["subject"], exam=d["exam"], url=d["url"], added_by=request.user)
        if f is not None:
            if f.size > settings.REFERENCE_MAX_BYTES:
                raise DomainError(f"The file is bigger than {settings.REFERENCE_MAX_BYTES // (1024 * 1024)} MB. Split the book into smaller PDFs.", "file_too_large")
            data = f.read()
            if not data.startswith(b"%PDF") and not f.name.lower().endswith((".txt", ".html", ".htm")):
                raise DomainError("Upload a PDF (or a .txt / .html file).", "unsupported_file")
            src.content_hash, src.original_filename = indexing.content_hash(data), safe_filename(f.name)
            if ReferenceSource.objects.filter(content_hash=src.content_hash).exists():
                raise Conflict("This exact file is already in the library.", "duplicate_reference")
            src.save()
            src.storage_path = f"references/{src.pk}/{src.original_filename}"
            try:
                get_storage().upload(src.storage_path, data, "application/pdf" if data.startswith(b"%PDF") else "text/plain")
            except Exception:                                                    # noqa: BLE001
                src.delete()
                raise DomainError("The file could not be saved to storage. Check the storage settings.", "storage_failed")
            src.save(update_fields=["storage_path", "updated_at"])
        else:
            src.save()
        log_admin_action(request.user, "reference_added", "reference", src.pk, {"title": src.title, "kind": src.kind}, request)
        _queue(src)
        src.refresh_from_db()
        return Response(ReferenceSourceSerializer(src).data, status=status.HTTP_201_CREATED)


class ReferenceDetailView(APIView):
    permission_classes = [IsFullAdmin]
    throttle_classes = []

    @extend_schema(responses=ReferenceSourceSerializer, tags=["admin"])
    def get(self, request, pk):
        return Response(ReferenceSourceSerializer(_get(pk)).data)

    @extend_schema(request=ReferenceUpdateSerializer, responses=ReferenceSourceSerializer, tags=["admin"])
    def patch(self, request, pk):
        src = _get(pk)
        ser = ReferenceUpdateSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        for k, v in ser.validated_data.items():
            setattr(src, k, v)
        src.save()
        log_admin_action(request.user, "reference_changed", "reference", src.pk, ser.validated_data, request)
        return Response(ReferenceSourceSerializer(src).data)

    @extend_schema(responses={204: None}, tags=["admin"])
    def delete(self, request, pk):
        src = _get(pk)
        path, title = src.storage_path, src.title
        src.delete()                                                             # chunks and questions are removed with it; no student data is touched
        if path:
            try:
                get_storage().delete(path)
            except Exception:                                                    # noqa: BLE001
                pass
        log_admin_action(request.user, "reference_deleted", "reference", pk, {"title": title}, request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class ReferenceReindexView(APIView):
    permission_classes = [IsFullAdmin]
    throttle_classes = []

    @extend_schema(request=None, responses=ReferenceSourceSerializer, tags=["admin"])
    def post(self, request, pk):
        src = _get(pk)
        if src.status == ReferenceSource.Status.AWAITING_FILE and not src.storage_path and not src.url:
            raise DomainError("Upload the PDF first.", "file_required")
        if src.status == ReferenceSource.Status.INDEXING:
            raise Conflict("This document is being indexed right now.", "already_indexing")
        src.status = ReferenceSource.Status.PENDING
        src.save(update_fields=["status", "updated_at"])
        _queue(src)
        src.refresh_from_db()
        return Response(ReferenceSourceSerializer(src).data)


class ReferenceFileView(APIView):
    """Attach (or replace) the PDF of an existing reference, then index it. Used for books that cannot be downloaded from a link."""
    permission_classes = [IsFullAdmin]
    parser_classes = [MultiPartParser, FormParser]
    throttle_classes = []

    @extend_schema(request=None, responses=ReferenceSourceSerializer, tags=["admin"])
    def post(self, request, pk):
        src = _get(pk)
        f = request.FILES.get("file")
        if f is None:
            raise DomainError("Choose a PDF file.", "file_required")
        if f.size > settings.REFERENCE_MAX_BYTES:
            raise DomainError(f"The file is bigger than {settings.REFERENCE_MAX_BYTES // (1024 * 1024)} MB. Split the book into smaller PDFs.", "file_too_large")
        data = f.read()
        if not data.startswith(b"%PDF") and not f.name.lower().endswith((".txt", ".html", ".htm")):
            raise DomainError("Upload a PDF (or a .txt / .html file).", "unsupported_file")
        h = indexing.content_hash(data)
        if ReferenceSource.objects.filter(content_hash=h).exclude(pk=src.pk).exists():
            raise Conflict("This exact file is already in the library under another name.", "duplicate_reference")
        old = src.storage_path
        src.original_filename, src.content_hash = safe_filename(f.name), h
        path = f"references/{src.pk}/{src.original_filename}"
        try:
            get_storage().upload(path, data, "application/pdf" if data.startswith(b"%PDF") else "text/plain")
        except Exception:                                                        # noqa: BLE001
            raise DomainError("The file could not be saved to storage. Check the storage settings.", "storage_failed")
        src.storage_path, src.status, src.error = path, ReferenceSource.Status.PENDING, ""
        src.save()
        if old and old != path:
            try:
                get_storage().delete(old)
            except Exception:                                                    # noqa: BLE001
                pass
        log_admin_action(request.user, "reference_file_uploaded", "reference", src.pk, {"title": src.title}, request)
        _queue(src)
        src.refresh_from_db()
        return Response(ReferenceSourceSerializer(src).data)


class ReferenceSearchView(APIView):
    """Admin test box: what would EXAMAI find in the library for this question text?"""
    permission_classes = [IsFullAdmin]
    throttle_classes = []

    @extend_schema(responses=OpenApiTypes.OBJECT, tags=["admin"])
    def get(self, request):
        from apps.questions.models import Question
        q = (request.query_params.get("q") or "").strip()[:300]
        if len(q) < 3:
            raise DomainError("Type at least 3 characters.", "query_too_short")
        probe = Question(text_en=q if not any("\u0900" <= c <= "\u097f" for c in q) else "", text_hi=q if any("\u0900" <= c <= "\u097f" for c in q) else "")
        probe.pk = None
        docs = library_docs(_Probe(probe))
        return Response({"results": [{"book": d["meta"]["document_title"], "chapter": d["meta"]["chapter"], "page": d["meta"]["page_number"],
                                      "priority": d["meta"]["priority"], "text": d["text"][:400]} for d in docs]})


class _Probe:
    """Minimal stand-in for a Question (text only) so the admin can test the library search without saving anything."""
    def __init__(self, q):
        self.text_en, self.text_hi = q.text_en, q.text_hi
