# mlverify Python API 參考

1.0 起，這份清單上的名稱是對外的承諾，跟命令、VERDICT、紀錄與台帳的形狀用同一套版本規則（`CHANGELOG.md` 表頭的「版本規則」）。清單以外的模組與名稱都算內部，任何版本都可能改，包括以底線開頭的名稱、各登記表的 dict 本身（`METRICS`、`FUSERS`…，查詢用 `get_*`）、`mlverify.cli_common`、`load_plan`、`export_subset`。`projects/` 裡的比賽程式碼也用到內部模組，它跟著 repo 一起改。

## 誰用哪一段

- **訓練腳本**：`mlverify.train` 的 `Session`、`MaterializedReader`、`Record`，與它們傳回的 `DatasetAccess`、`ManifestRow`、`EvidenceRef`、`CheckpointRecord`。用法見[命令參考](cli.md)訓練層的「收據與 provenance」。
- **程式產生的產物**：`ArtifactWriter`、`reuse`、`ArtifactSpec`、`InputRef`、`FileEntry`、`ArtifactManifest`，取得程式碼快照輸入的 `snapshot_inputs`、取得授權輸入的 `authorization_input`，與算出資料根目錄裡各個位置的 `DatasetPaths`。用法見命令參考的「不可變產物命令」。
- **插件**（`--plugin` 匯入的模組）：`--plugin` 到得了的六個登記表——轉換器、指標、σ_p 方法、融合器、輸出格式 writer、impact policy。每一個的 `register_*`（σ_p 方法以外各有一個 `get_*`）、它收的 Protocol 或函式、Protocol 方法收發的型別。每一軸的入口與慣例在 `.claude/skills/mlverify-extend-registry/contracts.md` 的「其餘六軸」（那張表的平台一列只給內建項目，見下一段）。
- **共用**：`mlverify.core.errors` 的例外（`.status` 是它在 VERDICT 的狀態，沒寫的是 ABORT）、`mlverify.core.time` 的 `utc_now` / `stamp`、`mlverify.__version__`；樣本、dataset card、split plan 與預測的型別。

另外六個登記表（任務、匯入器、匯出器、解碼器、稽核檢查、平台）在 1.x 只給 mlverify 自己的內建項目用：收 `--plugin` 的命令只有 `data diff`、`eval` 的 `ingest` / `measure` / `anchor` / `sigma` / `preregister` / `judge`、`fuse`、`submit stage` / `verify` 與 `next`；那六種形態要在 `data import`、`validate`、`split`、`export`、`materialize`、`audit`、`submit upload`、`sync` 用上，這些命令都不收 `--plugin`，所以它們的 Protocol 與共用函式不在承諾內，加一種內建形態照舊是 MINOR。切分策略沒有登記函式，也不在承諾內。

## 呼叫方式（清單看不出來的）

- `register_sigma_method(name, fn)`：框架呼叫 `fn(ctx)`，`ctx` 是 `SigmaContext`；`fn` 回傳 `(σ_p, 細節的 dict)`。
- `register_impact_policy(name, classifier, version=)`：框架對改過的樣本（新增與刪除的不算）的每個變動欄位呼叫 `classifier(path, before, after)`（`path` 是那個欄位的路徑字串，`before` / `after` 是那一列改版前後的整列 dict），回傳 `SemanticEffect` 或其字串值的 iterable，或 `None`（交給內建的判斷；回傳空的 iterable 也一樣）。
- `MaterializedReader`：`plan_id` 與 `subset` 要一起給或一起省略；在 `mlverify train run` 底下省略會被拒絕（`AccessDeniedError`）。
- `Session.access` 與 `DatasetAccess.open`：`subsets` 與 `roles` 恰好給一個。
- Protocol 的屬性一律要插件自己寫出來：類別上的值到不了沒有繼承 Protocol 的插件（例如 `register_metric` 沒看到 `higher_is_better` 就拒絕），所以清單上的 Protocol 屬性都不寫預設值。

## 承諾什麼

- 下面清單寫出來的東西：名稱與匯入路徑；參數的名稱、種類（只能用關鍵字的在 `*` 之後）、是否必填與預設值；欄位與實例屬性的名稱、是否必填、預設值與是否只能用關鍵字給（`[keyword-only]`）；Protocol 的成員；例外的狀態；以及上一節的呼叫方式。
- 預設值是常數或常數組成的容器時照實寫出（`frozenset` 依字面排序）；是其他物件時寫成 `...`。
- 標成 `[internal: use .current()]` 這類的 `__init__` 不在承諾內：那個物件要用標出的類別方法取得。
- **MAJOR**：移除或改名清單上的名稱、參數或欄位；新增必填的參數或欄位；選用的參數或欄位變成必填；改預設值（包括寫成 `...` 的那些）；改既有欄位、VERDICT 欄位或例外狀態的意思；改上一節的呼叫方式；Protocol 多一個成員，或 Protocol 方法多一個框架會傳的參數（舊插件會壞）。
- **MINOR**：新增名稱，給使用者呼叫的函式與方法多一個有預設值的參數，新增選用欄位。MINOR 可以替 Protocol 新增選用的掛鉤方法：外掛沒實作時框架走原本的方法。這不算「Protocol 多一個成員」。
- 外掛的登記名稱建議帶專案前綴（例如 `rsna.auc`），避免與之後新增的內建名稱相同。
- **不承諾**：型別標註的寫法、docstring、訊息措辭、清單沒列出的名稱與模組。
- `tests/unit/test_public_api.py` 從程式碼產生同一份清單、跟這裡比對：上面寫出來的東西一變就失敗，寫成 `...` 的預設值改了、呼叫方式改了它看不出來，要人判。它失敗時先在 CHANGELOG 判定 MAJOR 或 MINOR，再用 `uv run python tests/unit/test_public_api.py --write` 重寫清單。

## 清單

`[property]` 是唯讀屬性，`[attribute]` 是實例屬性，`[classmethod]` 是類別方法；`[model]` 是 pydantic 模型、`[dataclass]` 與 `[frozen dataclass]` 是 dataclass、`[protocol]` 是插件要長成的樣子（結構相符即可，不用繼承）。欄位寫成 `.名稱`，有預設值的寫成 `.名稱 = 預設值`。

<!-- public-api:begin -->
```text
# mlverify
mlverify.__version__: str

# mlverify.core.errors
class mlverify.core.errors.MLverifyError  [exception]
    .status = 'ABORT'
    .location [attribute]
    .fields [attribute]
    .cli_warnings [attribute]
    .__init__(self, message, *, location=None, fields=None, cli_warnings=())
class mlverify.core.errors.ValidationFailed(MLverifyError)  [exception]
    .status = 'FAIL'
class mlverify.core.errors.IntegrityError(MLverifyError)  [exception]
    .status = 'FAIL'
class mlverify.core.errors.RegistryError(MLverifyError)  [exception]
class mlverify.core.errors.PlanMismatchError(MLverifyError)  [exception]
class mlverify.core.errors.SealedSubsetError(MLverifyError)  [exception]
    .status = 'FAIL'
class mlverify.core.errors.InvariantError(MLverifyError)  [exception]
class mlverify.core.errors.GuardrailError(MLverifyError)  [exception]
class mlverify.core.errors.PlatformError(MLverifyError)  [exception]
    .status = 'FAIL'
class mlverify.core.errors.PlatformTimeout(PlatformError)  [exception]
class mlverify.core.errors.AccessDeniedError(MLverifyError)  [exception]
    .status = 'FAIL'

# mlverify.core.time
def mlverify.core.time.utc_now()
def mlverify.core.time.stamp(dt=None)

# mlverify.train
class mlverify.train.Session  [class]
    .run_id [attribute]
    .data_root [attribute]
    .__init__ [internal: use .current()]
    .current(cls, data_root=None) [classmethod]
    .attempt [property]
    .register_checkpoint(self, path, *, final=False)
    .note(self, key, value)
    .attach_evidence(self, name, path, *, role=None)
    .attach_labels(self, label_set_id)
    .access(self, *, subsets=None, roles=None, purpose='train', unseal_reason=None, notes='')
class mlverify.train.MaterializedReader  [class]
    .card [attribute]
    .ids [attribute]
    .access [attribute]
    .__init__(self, name, mode_dir, *, plan_id=None, subset=None, unseal=False, reason=None, purpose=None, access=None, data_root=None, configs_root=None, verify=False)
    .close(self)
    .__enter__(self)
    .__exit__(self, exc_type, exc, tb)
    .__len__(self)
    .__iter__(self)
    .sample(self, sample_id)
    .rows(self, sample_id)
    .__getitem__(self, sample_id)
class mlverify.train.Record  [frozen dataclass]
    .sample_id
    .sample
    .labels
    .arrays

# mlverify.train.schema
class mlverify.train.schema.CheckpointRecord  [model]
    .path
    .sha256
    .bytes
    .registered_at
    .attempt
    .final = False
    .source = 'glob'

# mlverify.data.access.access
class mlverify.data.access.access.DatasetAccess  [class]
    .card [attribute]
    .plan [attribute]
    .allowed [attribute]
    .roles [attribute]
    .purpose [attribute]
    .__init__ [internal: use .open()]
    .open(cls, name, plan_id, *, subsets=None, roles=None, purpose='custom', unseal_reason=None, caller=None, binding=None, run_id=None, notes='', data_root=None, configs_root=None) [classmethod]
    .subset_of(self, sample_id)
    .ids(self, subset)
    .iter(self, subset)
    .records(self, subset)
    .by_id(self, sample_id)
    .close(self)
    .__enter__(self)
    .__exit__(self, exc_type, exc, tb)

# mlverify.data.evidence_ref
class mlverify.data.evidence_ref.EvidenceRef  [model]
    .name
    .role
    .kind
    .artifact_id
    .manifest_sha256
    .attempt = None
    .attached_at
    .binding

# mlverify.data.materialize.manifest
class mlverify.data.materialize.manifest.ManifestRow  [model]
    .sample_id
    .view
    .seq_id
    .src
    .srcs = None
    .out
    .shape
    .dtype
    .resize
    .window
    .exif_policy
    .decoder
    .decoder_version
    .sha256
    .bytes
    .materialized_at

# mlverify.artifact.writer
class mlverify.artifact.writer.ArtifactWriter  [class]
    .spec [attribute]
    .dir [attribute]
    .manifest [attribute]
    .__init__ [internal: use .create()]
    .create(cls, spec, *, data_root) [classmethod]
    .__enter__(self)
    .__exit__(self, exc_type, exc, tb)
    .write_bytes(self, name, data)
    .write_text(self, name, text)
    .write_json(self, name, obj)
    .add_file(self, name, src)
    .reserve(self, name)
    .commit(self)

# mlverify.artifact.store
def mlverify.artifact.store.reuse(spec, data_root, *, check_files=False)

# mlverify.artifact.schema
class mlverify.artifact.schema.ArtifactSpec  [model]
    .kind
    .id
    .dataset = None
    .plan_id = None
    .seed = None
    .params = {}
    .inputs = []
    .id_pattern = None
    .supersedes = None
    .supersedes_reason = None
    .notes = ''
class mlverify.artifact.schema.InputRef  [model]
    .name
    .path = None
    .sha256 = None
class mlverify.artifact.schema.FileEntry  [model]
    .name
    .bytes
    .sha256
class mlverify.artifact.schema.ArtifactManifest  [model]
    .schema_version = 1
    .spec
    .files
    .created_at
    .mlverify_version
    .supersedes_sha256 = None
    .bytes [property]
    .file(self, name)

# mlverify.code.process
def mlverify.code.process.snapshot_inputs(data_root, extra_roots=())

# mlverify.artifact.authorization
def mlverify.artifact.authorization.authorization_input(data_root, authorization_id)

# mlverify.data.schema
class mlverify.data.schema.View  [model]
    .path
    .width = None
    .height = None
    .role = None
    .seq_id = None
    .seq_index = None
    .meta = {}
class mlverify.data.schema.Box  [model]
    .x
    .y
    .w
    .h
    .category_id
    .view = 0
    .meta = {}
class mlverify.data.schema.Mask  [model]
    .category_id
    .view = 0
    .rle = None
    .polygon = None
    .path = None
    .meta = {}
class mlverify.data.schema.Labels  [model]
    .cls = None
    .targets = None
    .boxes = None
    .masks = None
    .extra = {}
class mlverify.data.schema.Sample  [model]
    .sample_id
    .views
    .labels = None
    .label_source
    .group = None
    .meta = {}
class mlverify.data.schema.Category  [model]
    .id
    .name
    .meta = {}
class mlverify.data.schema.SourceInfo  [model]
    .importer
    .importer_version
    .raw_path
    .raw_hash
    .license
    .url
    .downloaded_at
    .notes = ''
    .raw_manifest_mode = 'full'
class mlverify.data.schema.DatasetCard  [model]
    .name
    .task
    .categories = []
    .image_root
    .source
    .created_at
    .sample_count
    .samples_hash
    .exif_policy = 'stored'
    .schema_version = 1

# mlverify.data.dataset
class mlverify.data.dataset.Dataset  [class]
    .card [attribute]
    .samples [attribute]
    .__init__(self, card, samples)
    .by_id [property]
    .validate(self)
    .from_parts(cls, card, samples) [classmethod]
    .load_card(cls, name, *, data_root=None, configs_root=None) [classmethod]
    .load(cls, name, *, data_root=None, configs_root=None, verify_hash=True) [classmethod]
    .save(self, paths)
    .subset(self, name, plan, *, unseal=False, reason=None, caller=None, paths=None)

# mlverify.data.split
class mlverify.data.split.SubsetSpec  [model]
    .name
    .role
    .ratio
class mlverify.data.split.SplitPlan  [model]
    .plan_id
    .dataset
    .dataset_hash
    .strategy
    .params
    .subsets
    .assignment
    .created_at
    .subset(self, name)
    .ids_in(self, name)

# mlverify.core.paths
class mlverify.core.paths.DatasetPaths  [frozen dataclass]
    .name
    .data_root
    .configs_root
    .resolve(cls, name, *, data_root=None, configs_root=None) [classmethod]
    .raw_dir [property]
    .dataset_dir [property]
    .samples_jsonl [property]
    .raw_manifest [property]
    .cache_dir [property]
    .config_dir [property]
    .card_yaml [property]
    .splits_dir [property]
    .plan_json(self, plan_id)
    .unseal_jsonl(self, plan_id)
    .runs_dir [property]
    .run_dir(self, run_id)
    .measure_dir [property]
    .prereg_dir [property]
    .prereg_log [property]
    .submit_yaml [property]
    .configs_submissions_log [property]
    .submit_dir [property]
    .submission_dir(self, submission_id)
    .backup_dir [property]
    .backup_log [property]
    .backup_manifest(self, manifest_id)
    .resolve_image_root(self, card)

# mlverify.measure.schema
class mlverify.measure.schema.PredBox  [model]
    .x
    .y
    .w
    .h
    .category_id
    .score
    .view = 0
class mlverify.measure.schema.PredMask  [model]
    .category_id
    .score
    .view = 0
    .rle = None
    .polygon = None
    .meta = {}
class mlverify.measure.schema.Prediction  [model]
    .sample_id
    .boxes = None
    .masks = None
    .scores = None
    .targets = None
    .payload_field(self)
class mlverify.measure.schema.MetricResult  [model]
    .value
    .per_class = None
    .n

# mlverify.measure.converters.base
class mlverify.measure.converters.base.Converter  [protocol]
    .name
    .version
    .convert(self, src, ctx)
class mlverify.measure.converters.base.ConvertContext  [frozen dataclass]
    .dataset
    .subset_ids
    .export_dir = None
    .options = {}
def mlverify.measure.converters.base.register_converter(converter)
def mlverify.measure.converters.base.get_converter(name)

# mlverify.measure.metrics.base
class mlverify.measure.metrics.base.Metric  [protocol]
    .name
    .version
    .tasks
    .defaults
    .higher_is_better
    .compute(self, samples, predictions, card, params)
def mlverify.measure.metrics.base.register_metric(metric)
def mlverify.measure.metrics.base.get_metric(name)

# mlverify.measure.sigma
class mlverify.measure.sigma.SigmaSpec  [model]
    .dataset
    .plan_id
    .metric
    .params = {}
    .method
    .subsets = []
    .run_id = None
    .prior = None
    .note = ''
    .resamples = 200
    .seed = 0
    .data_root = None
    .configs_root = None
class mlverify.measure.sigma.SigmaContext  [frozen dataclass]
    .spec
    .paths
    .plan
    .params
    .pk
def mlverify.measure.sigma.register_sigma_method(name, fn)

# mlverify.fuse.fusers.base
class mlverify.fuse.fusers.base.Fuser  [protocol]
    .name
    .version
    .payloads
    .defaults
    .check_params(self, params)
    .fuse(self, members, ctx)
class mlverify.fuse.fusers.base.FuseContext  [frozen dataclass]
    .dataset
    .subset
    .ids
    .samples
    .params
class mlverify.fuse.fusers.base.MemberPredictions  [frozen dataclass]
    .run_id
    .weight
    .predictions
def mlverify.fuse.fusers.base.register_fuser(fuser)
def mlverify.fuse.fusers.base.get_fuser(name)

# mlverify.submit.writers.base
class mlverify.submit.writers.base.Writer  [protocol]
    .name
    .version
    .payloads
    .file_name
    .options
    .write(self, preds, ctx)
class mlverify.submit.writers.base.WriteContext  [frozen dataclass]
    .dataset
    .samples
    .options
    .out
class mlverify.submit.writers.base.WriteResult  [frozen dataclass]
    .rows
    .samples
    .missing
    .fields = {}
def mlverify.submit.writers.base.register_writer(writer)
def mlverify.submit.writers.base.get_writer(name)

# mlverify.provenance.policy
class mlverify.provenance.policy.ImpactPolicy  [frozen dataclass]
    .name
    .version
    .classify
def mlverify.provenance.policy.register_impact_policy(name, classifier, *, version='1')
def mlverify.provenance.policy.get_impact_policy(name)

# mlverify.provenance.schema
class mlverify.provenance.schema.SemanticEffect  [enum]
    .INPUT_AFFECTING = 'INPUT_AFFECTING'
    .TRAINING_AFFECTING = 'TRAINING_AFFECTING'
    .SPLIT_AFFECTING = 'SPLIT_AFFECTING'
    .EVALUATION_AFFECTING = 'EVALUATION_AFFECTING'
    .DISPLAY_ONLY = 'DISPLAY_ONLY'
    .UNKNOWN = 'UNKNOWN'
```
<!-- public-api:end -->
