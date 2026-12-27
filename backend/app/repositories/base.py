"""Yükleme deposunun arayüzü.

Uç noktalar yalnızca bu arayüzü bilir. `DATABASE_URL` tanımlıysa
`PostgresSubscriberRepository`, değilse bellek içi depo kullanılır.

Sözleşme:
- `save_import` aboneleri, `pending` durumundaki analizi ve ikisi arasındaki bağlantıları
  birlikte yazar ya da hiçbirini yazmaz. Depolama hatasında `RepositoryError` fırlatılır;
  hata başarılı yükleme olarak bildirilemez.
- (subscriber_id, snapshot_date) daha önce kayıtlıysa önceki kayıt korunur ve yeni satır
  `conflicts` listesinde döner (Görev Planı §2, yinelenen kayıt kuralı).
- Hiç kayıt yazılmadıysa analiz açılmaz ve `analysis_id` None olur.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol, Sequence

from app.repositories.analysis_jobs import (
    DEFAULT_BUDGET_TRY,
    DEFAULT_SUPPORT_SLOTS,
    AnalysisJob,
    SavedRecord,
)
from app.services.analyzer import AnalyzerInfo
from app.services.csv_import import SubscriberRecord


class RepositoryError(Exception):
    """Depolama okunamadığında ya da yazılamadığında fırlatılır."""


@dataclass(frozen=True)
class NewRun:
    """Yüklemeyle açılacak analizin `analysis_runs` alanları."""

    dataset_snapshot_id: str
    """Yüklenen dosyanın SHA-256 özeti."""
    churn_model_name: str
    churn_model_version: str
    laya_model_version: str | None
    selection_algorithm_name: str
    selection_algorithm_version: str
    initial_budget_try: Decimal = DEFAULT_BUDGET_TRY
    initial_support_slots: int = DEFAULT_SUPPORT_SLOTS
    initiated_by_user_id: int | None = None

    @classmethod
    def for_analyzer(
        cls, dataset_snapshot_id: str, info: AnalyzerInfo, initiated_by_user_id: int | None = None
    ) -> NewRun:
        return cls(
            dataset_snapshot_id=dataset_snapshot_id,
            churn_model_name=info.churn_model_name,
            churn_model_version=info.churn_model_version,
            laya_model_version=info.laya_model_version,
            selection_algorithm_name=info.selection_algorithm_name,
            selection_algorithm_version=info.selection_algorithm_version,
            initiated_by_user_id=initiated_by_user_id,
        )


@dataclass(frozen=True)
class ImportSaveResult:
    saved: list[SavedRecord] = field(default_factory=list)
    conflicts: list[SubscriberRecord] = field(default_factory=list)
    analysis_id: str | None = None


class AnalysisStore(Protocol):
    def get(self, analysis_id: str) -> AnalysisJob | None: ...

    def get_latest(self) -> AnalysisJob | None: ...

    def load_scope(self, analysis_id: str) -> list[SavedRecord]:
        """Analizin kapsadığı kayıtlar, dosyadaki sırayla."""
        ...

    def mark_running(self, analysis_id: str) -> object: ...

    def mark_completed(
        self,
        analysis_id: str,
        *,
        scope: Sequence[SavedRecord],
        results: Sequence[dict[str, Any]],
        summary: dict[str, Any],
        error_count: int,
        elapsed_ms: int,
    ) -> object:
        """`results`, `scope` ile aynı sıradadır. Sonuçlar ve bitiş durumu birlikte yazılır."""
        ...

    def mark_failed(self, analysis_id: str, reason: str) -> object: ...

    def fail_interrupted_runs(self) -> int:
        """Sunucu kapanınca yarıda kalan analizleri `failed` yapar; sayısını döndürür."""
        ...

    def close(self) -> None:
        """Sunucu kapanırken çağrılır."""
        ...


@dataclass(frozen=True)
class ResultQuery:
    """Abone listesinin filtreleri. None olan filtre uygulanmaz."""

    page: int = 1
    page_size: int = 20
    sort: str = "risk_desc"
    search: str | None = None
    risk_level: str | None = None
    review_status: str | None = None
    decision: str | None = None
    """`undecided`: karar yok. Teklif çıkmayan aboneler de buna girer."""
    category: str | None = None
    cancellation_intent: bool | None = None
    last_login_days: int | None = None
    """Son giriş, kayıt gününden en çok bu kadar gün önce olmalıdır."""


@dataclass(frozen=True)
class ResultPage:
    rows: list[dict[str, Any]]
    total: int


class ResultStore(Protocol):
    """Tamamlanmış analizlerin sonuçları."""

    def list_results(self, analysis_id: str, query: ResultQuery) -> ResultPage: ...

    def get_result(self, result_id: str) -> dict[str, Any] | None: ...

    def mark_reviewed(self, result_id: str, user_id: int) -> dict[str, Any] | None:
        """İlk incelemeyi kaydeder, tekrarında onu döndürür. Sonuç yoksa None."""
        ...


ADMIN_ROLE = "Sistem Yöneticisi"
OFFICER_ROLE = "Müşteri İlişkileri Yetkilisi"


@dataclass(frozen=True)
class UserAccount:
    user_id: int
    username: str
    display_name: str
    role: str
    status: str
    is_protected: bool
    password_hash: str = field(repr=False)


class UserStore(Protocol):
    """Hesaplar ve `system_settings` içindeki yönetici ayarları."""

    def find(self, username: str) -> UserAccount | None: ...

    def load_for_session(self, user_id: int) -> tuple[UserAccount, int] | None:
        """Hesabın şu anki durumu ve ayarlardaki oturum süresi (dakika)."""
        ...

    def set_password(self, username: str, password_hash: str) -> bool: ...

    def list_users(self, page: int, page_size: int) -> tuple[list[UserAccount], int]:
        """Sayfadaki hesaplar ve toplam hesap sayısı."""
        ...

    def set_status(self, user_id: str, status: str) -> UserAccount | None:
        """Hesabın son hali. Korumalı hesap değiştirilmeden döner; hesap yoksa None."""
        ...

    def read_settings(self) -> dict[str, Any]: ...

    def save_settings(
        self, session_timeout_minutes: int, notifications_enabled: bool, user_id: int
    ) -> dict[str, Any]: ...


class DecisionRefused(Exception):
    """Öneri karara uygun değil. `code`, ortak sözleşmedeki hata kodudur."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class DecisionStore(Protocol):
    def apply_demo_outcomes(self) -> int:
        """Önceden tanımlı, boş demo takiplerini tamamlar."""
        ...

    def decide(self, recommendation_id: str, user_id: int, decision: str) -> dict[str, Any]:
        """Kararı ve onayda takibi birlikte yazar. Öneri uygun değilse `DecisionRefused`."""
        ...

    def list_outcomes(
        self, analysis_id: str, status: str | None, page: int, page_size: int
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        """Onaylı takiplerin istenen sayfası ve duruma göre sayıları.

        Sayılar filtreden ve sayfadan bağımsızdır; üç durum da her zaman bulunur.
        """
        ...


class SubscriberRepository(Protocol):
    @property
    def analyses(self) -> AnalysisStore:
        """Bu deponun açtığı analizlerin durumu."""
        ...

    @property
    def results(self) -> ResultStore | None:
        """Bellek deposu sonuçları tutmaz; orada None olur."""
        ...

    @property
    def users(self) -> UserStore | None:
        """Bellek deposunda hesap yoktur; orada None olur."""
        ...

    @property
    def decisions(self) -> DecisionStore | None:
        """Bellek deposunda öneri kaydı yoktur; orada None olur."""
        ...

    def save_import(self, records: Sequence[SubscriberRecord], run: NewRun) -> ImportSaveResult: ...
