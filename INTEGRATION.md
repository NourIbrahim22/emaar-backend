# ربط واجهة إعمار

## التشغيل

من مجلد الباك إند شغّل `.venv\Scripts\python manage.py migrate` ثم `.venv\Scripts\python manage.py runserver`.
من مجلد الواجهة شغّل `npm run dev`. يتصل العميل افتراضياً بـ `http://127.0.0.1:8000` ويمكن ضبط `VITE_API_BASE_URL` دون إضافة `/api`. يحتاج Mapbox إلى `VITE_MAPBOX_TOKEN`. يسمح الخادم محلياً بأصول localhost و127.0.0.1 على 5173 و5174 و4173.

## الحسابات

يقبل التسجيل الذاتي الأدوار الخمسة عبر role_name. يضيف الترحيل accounts.0002_seed_roles الأدوار الناقصة ويحتفظ بصلاحيات الأدوار الموجودة. يستطيع أي زائر اختيار admin أو gov_employee والحصول على صلاحيات الدور داخل التطبيق فوراً. لا يمنح التسجيل صلاحيات Django staff أو superuser. قبل النشر العام، قيّد إسناد الأدوار الإدارية بدعوة أو موافقة موثوقة.

يستقبل login القيمة في username. يطابق اسم المستخدم أولاً، ثم البريد دون حساسية لحالة الأحرف إذا كان فريداً. يعيد بيانات المستخدم ودوره المسجّل مع access وrefresh. يقرأ العميل الدور من me ويحفظ الرمزين في localStorage. يحاول تجديد الجلسة مرة عند 401. يحظر logout رمز التجديد المرسل.

تحديث me/2fa/ يخزّن الخيار فقط. لا يوجد تحدٍّ ثانٍ.

تفتح صفحة `/forgot-password` من رابط تسجيل الدخول. يرسل العميل `email` إلى `POST /api/accounts/password-reset/`. يعيد الخادم الرسالة نفسها برمز 200 لكل بريد صحيح الصيغة. في التطوير فقط يعيد `reset_token` للحساب النشط، ويمرره العميل كاملاً في الحقل `token` مع `new_password` إلى `POST /api/accounts/password-reset/confirm/`.

قبل النشر اضبط `DJANGO_DEBUG=false` صراحةً، فالقيمة الافتراضية محلياً تفعّل عرض رمز الاختبار. اضبط بريد Django للإرسال واترك `PASSWORD_RESET_EMAIL_ENABLED=true`. عيّن `PASSWORD_RESET_FRONTEND_URL` إلى عنوان صفحة الاستعادة الكامل والموثوق عبر HTTPS لإدراج الرابط في البريد. عند غيابه تصل رسالة بالرمز للإدخال اليدوي. لا تعرض خادم التطوير للعامة.

## التقييمات والمهام

تبدأ المسارات من `/api/assessments/damage-assessments/`. يسمح للمهندس وموظف الإدارة بالتشغيل والمراجعة والاعتماد والتصدير والتكلفة وإعادة الفتح. يستطيع المشرف قراءة التقييمات. يستطيع الفريق الميداني قراءة وتحديث التحقق للتقييمات المسندة إليه. عند الإحالة يمكن إرسال assigned_user بمعرّف عضو الفريق وreason لسبب الإحالة. لا يزال security_warning مدعوماً. تظهر في my/ المهام المسندة فقط. يتطلب reopen/ قيمة reason، وتقبل verify/ قيمة verified منطقية. لا توجد درجة ثقة حتى يكتبها نموذج التحليل.

تعمل الإشعارات عبر save، ولا تعمل عند استخدام QuerySet.update أو bulk_update. يصدر تنبيه الميزانية عند انتقال مجموع total_item_cost من ضمن الميزانية إلى فوقها. يعكس التقدير لا الصرف الفعلي. يتلقى التنبيه موظفو الإدارة والمانحون المرتبطون بالمشروع. يحصي dashboard الأصول المتضررة والمناطق المميزة حسب p_code والمشاريع المعتمدة أو قيد التنفيذ ومجموع ميزانياتها. يعيد مؤشرا المشاريع صفراً حتى تضيف زميلة التكاليف حقل حالة المشروع.

يقرأ العميل الأسماء وتسلسل P-codes من API الحدود ويعرض أشكال ملفات GeoJSON نفسها المستخدمة في الاستيراد. تستخدم واجهة التدقيق شرطة للحقول المفقودة.

## الملفات

- `apps/accounts/{serializers,views,urls}.py` لتسجيل الدخول وإدارة الحساب والصلاحيات.
- `apps/geoassets/models.py` وترحيل 0002 لحالة المراجعة والصور والثقة والتحقق.
- `apps/assessments/{apps,models,permissions,serializers,views,urls,reviews,signals,test_integration}.py` وترحيلا 0002 و0003 للمراجعة والمهام والربط والاختبارات.
- `config/{settings,cors}.py` لدعم حظر التجديد وطلبات الواجهة المحلية وتصدير CSV وGeoJSON.
- في src تغيرت `lib/{api,mapData}.ts` و`contexts/AuthContext.tsx` و`components/{RegisterForm,layout/Topbar,map/MapView,map/InteractiveMap}.tsx` و`features/{auth/pages/LoginPage,audit-log/AuditLogPage,map/MapPage,field-tasks/FieldTasksPage,field-tasks/FieldTaskDetailsPage,costs/CreateProjectModal}.tsx`.
- شمل إصلاح TypeScript أيضاً `types/project.types.ts` و`components/search/GlobalSearch.tsx` وصفحات CostsPage وProjectDetailsPage للتكاليف وDamageAnalysisPage وDashboardPage وKPIsSummaryPage وMaterialPricesPage وPendingReviewsPage وPrioritiesPage وProjectsPage وReportsPage وTransparencyPage وUsersPage.

## TODO للفريق

- Celery وRedis وAI لتشغيل المهمة المعلقة وحفظ نتيجة U-Net ودرجة الثقة وتحديث الحالة عبر save.
- MinIO لرفع الصور وإرجاع مساراتها.
- costs APIs والتقارير المخصصة وحزمة المشروع وPDF. يتطلب Report مشروعاً ولا توجد علاقة حالياً بين المشروع وصور الأصول وهندستها. يلزم أيضاً مصدر للمصروف الفعلي وحالة المشروع.
- استيراد HDX وحساب MCDA وترتيب الأولويات.

## لوحة التحكم /dashboard

يستخدم كل دور شارة الإشعارات الخاصة به. يعرض الشريط الجانبي دور الحساب، ويأتي اسم المستخدم من me. تستبدل اللوحة الاسم والأرقام والنشاط التجريبي ببيانات الحساب وإشعاراته. تعرض عدد الأصول المتضررة كوحدات عددية، وتخفي المقارنات الزمنية التجريبية لغياب سجل تاريخي. تفترض أن allocated_budget بالدولار وفق وحدة العرض الأصلية.

| الدور | البطاقات |
| --- | --- |
| engineer | الأصول المتضررة، المناطق، المهام المسندة إليه |
| gov_employee | الأصول المتضررة، المناطق، المشاريع النشطة، الميزانية، المخاطر النشطة |
| donor | المشاريع النشطة، الميزانية، وخريطة حدود دون طبقات تفصيلية |
| field_team | المهام الشخصية والمخاطر النشطة التي أبلغ عنها |
| admin | جميع المؤشرات للعرض |

- يجمع `apps/assessments/reviews.py` الأعداد وتوزيع الدرجات الأربع حسب الدور. أضيفت فلاتر المهام والإشعارات ونطاق المخاطر إلى `apps/assessments/views.py`. يدعم `apps/assessments/serializers.py` إسناد المهام إلى مهندس نشط أو عضو فريق ميداني. يبقى مسار الإحالة الميدانية للتقييم مخصصاً للفريق الميداني.
- يضيف `apps/geoassets/views.py` التصفية حسب التحقق والبحث باسم المنطقة أو UUID ويعيد `apps/geoassets/serializers.py` قيمة verified.
- يختبر `apps/assessments/test_dashboard.py` الأدوار والفلاتر وقاعدة البيانات الفارغة. للتشغيل استخدم `python manage.py test apps.assessments --keepdb`.
- في الواجهة يتولى `src/lib/api.ts` الاستدعاءات و`src/contexts/AuthContext.tsx` بيانات الحساب. تعرض `src/features/dashboard/DashboardPage.tsx` البطاقات والنشاط وتعرض `src/components/map/MapView.tsx` توزيع الدرجات الوارد من dashboard. تشارك `src/components/layout/{MainLayout,Topbar,Sidebar}.tsx` بيانات الحساب والإشعارات. صفحة /summary المستقلة خارج نطاق هذا الربط.

## تحليل الأضرار للمهندس

اختر المنطقة والأصل من /damage-analysis، وأدخل مفتاحي التخزين أو رابطَي الصورتين. السحب والاختيار المحلي للمعاينة فقط. مسار satellite-uploads/ يقبل سجلاً وصفياً لمسار موجود ولا يستقبل محتوى الملف. يمكن عرض الصور من روابط HTTP وHTTPS القابلة للوصول، وتحتاج المفاتيح الخاصة إلى رابط قراءة من فريق التخزين.

يحفظ run/ المسارين وينشئ ProcessingJob بحالة pending. يتابع المتصفح الحالة من processing-jobs/ ويحدّث النتيجة والتكلفة عند اكتمالها. لا يُحاكى إتمام التحليل داخل التطبيق. يعرض السجل مهمات المستخدم. اختيار مهمة يفتح الحالة الحالية للأصل، إذ لا يحفظ النموذج نسخة مستقلة من نتائج كل تشغيل. تبقى درجة الضرر المسجلة سابقاً مميزة أثناء الانتظار. لا تمثل نتيجة للصور الجديدة.

### التعديلات

- `apps/geoassets/models.py` و`apps/geoassets/migrations/0003_spatialasset_probabilities_and_more.py` يضيفان spatial_confidence وprobabilities الاختياريين. مفاتيح الاحتمالات هي intact وminor وmajor وdestroyed.
- `apps/assessments/models.py` و`apps/assessments/migrations/0004_processingjob_created_at.py` يضيفان وقت الإنشاء للمهام الجديدة. `serializers.py` و`views.py` في التطبيق نفسه يعرضان التاريخ ويدعمان تصفية السجل حسب الأصل أو المستخدم.
- `apps/assessments/permissions.py` و`apps/assessments/reviews.py` يحددان صلاحية المراجعة، ويقبلان notes للتعديل وreason للإحالة وإعادة الفتح. يعرض field-team/ أسماء ومعرّفات الأعضاء النشطين للإسناد. إذا لم يُختر عضو تبقى المهمة غير مسندة ويُشعر الفريق. يرد approve/ بالتقدير ضمن estimated_cost، ويتيح مسار cost/ قراءته.
- `apps/costs/services.py` يقرأ أحدث سعر لكل مادة. لا يعدل أسعار المواد أو ينشئ بنود كميات. تستخدم المعاملات 0 و0.15 و0.45 و0.85 حسب الدرجة. تُقرّب تكلفة كل بند إلى منزلتين قبل جمعها. الوحدات مأخوذة من شاشة المواد، ويعامل حديد تسليح كاسم بديل لحديد. لا يحدد نموذج السعر عملة، لذا يفترض جمع الأسعار بعملة موحدة. التقدير متغير حسب الأسعار الحالية ولا يُحفظ في الأصل.
- ثقة التكلفة مبنية على تغطية الأسعار. ست مواد تعطي high، ومن ثلاث إلى خمس medium، وأقل من ثلاث low. يرجع غياب الأسعار أو عدم توفر تصنيف قائمة فارغة وإجمالياً صفراً. لا تُحسب المواد الناقصة ضمن المجموع.
- `apps/assessments/test_analysis.py` و`apps/assessments/test_integration.py` يغطيان التكاليف والصلاحيات والمراجعة والإشعارات والتصدير.
- ضمن واجهة React يتولى `src/lib/api.ts` طلبات التحليل وتنزيل الملفات بالمصادقة. في `src/features/damage-analysis/` يربط `useAnalysis.ts` الاختيار والسجل والحالة والتكلفة، ويضيف `AnalysisControls.tsx` بطاقة التكلفة وإجراءات المراجعة والتصدير، وتعرض `DamageAnalysisPage.tsx` المقارنة والتقييم والإحالة.

### TODO

يبقى تشغيل Celery وRedis، ومعالجة الصور بنموذج AI وكتابة النتيجة قبل تغيير حالة المهمة إلى completed، وربط MinIO ورفع الصور، وواجهات costs الكاملة، وMCDA، واستيراد HDX ضمن عمل الفريق المختص.

## الاستيراد المتزامن من OpenStreetMap

ثبّت متطلبات الاتصال في بيئة المشروع باستخدام `python -m pip install -r requirements-osm.txt` ثم شغّل `python manage.py migrate`. من حساب مهندس افتح /damage-analysis ثم «استيراد OSM». يفتح التبويب النموذج مباشرة ويعرض السجل أسفل الصفحة.

- يرسل النموذج إلى `POST /api/geo/osm-imports/fetch/` معرّف المنطقة UUID في `p_code` والطبقة `buildings` أو `roads` في `layer`. عند غياب `bbox` أو إرساله فارغاً أو بقيمة `null` يحسب الخادم المستطيل المحيط بحدود المنطقة من `AdminBoundary.geom`. إذا لم تتوفر الحدود يعيد 400. يمكن لعميل API تمرير نطاق صريح مثل `[36.2, 37.15, 36.203, 37.153]` بترتيب الجنوب والغرب والشمال والشرق. تُحفظ الأشكال الكاملة التي يعيدها Overpass دون قصّها على حدود المنطقة.
- يطلب الخادم ways التي تحمل building أو highway عبر Overpass بمهلة استعلام 60 ثانية ومهلة اتصال وقراءة 90 ثانية لكل محاولة. يقسّم النطاق الذي تتجاوز مساحته 0.05 درجة مربعة إلى 4 أجزاء، أو 16 جزءاً إن تجاوزت درجة مربعة واحدة. تُستبعد الأشكال غير الصالحة ويُحسب كل معرّف مرة واحدة.
- عند أخطاء الاتصال أو الاستجابة الناقصة أو رموز 429 و502 و503 و504، يجرّب الخادم ثلاثة خوادم بالتتابع، ثم ينتظر 15 ثانية ويكرّر الدورة مرة واحدة. إذا استمر فشل النطاق مع ظهور 502 أو 504 أو انقطاع التنزيل أو نقص البيانات، يُقسّم مرة إضافية للنطاق الصغير وحتى مرتين للنطاق الكبير. قد يستغرق الطلب المتزامن عدة دقائق. تُجمع النتائج في ملف مؤقت مضغوط قبل الحفظ في معاملة واحدة. عند تعذّر إكمال الجلب يعود 502 ويُحفظ سجل واحد بحالة failed وعدد صفر للنطاق الأصلي.
- تخزن المباني كمضلعات SpatialAsset بدرجة ضرر غير محددة. المساحة تقريبية وفق المعادلة المطلوبة `poly.area * 111319.49 ** 2` ولا تصحح اختلاف طول درجة الطول بحسب خط العرض. تخزَّن الطرق في RoadSegment. يمنع osm_way_id التكرار ضمن كل طبقة ويحافظ على تقييمات الأصول السابقة. إعادة الطلب لا تستبدل الأشكال المعروفة.
- يسجّل `POST /api/geo/osm-imports/` طلباً فقط بحالة queued عبر imported_layer وp_code وbbox الاختياري. لا يبدأ مهمة خلفية. عنوانا القراءة هما `GET /api/geo/osm-imports/` و`GET /api/geo/osm-imports/<uuid>/`. يقرأ كل مستخدم سجلاته فقط باستثناء الإدارة والمشرف اللذين يقرآن جميع السجلات.
- ملفات الباك ضمن apps/geoassets هي `osm_service.py` للجلب والحفظ و`models.py` و`migrations/0004_osmimportlog_bbox_osmimportlog_p_code_and_more.py` للبنية و`permissions.py` لتوضيح صلاحية المهندس و`serializers.py` للتحقق و`views.py` و`urls.py` للمسارات بما فيها `GET /api/geo/roads/`. يختبر `test_osm.py` الصلاحيات والإحداثيات والفشل ومنع التكرار دون اتصال خارجي.
- ضمن src يعرض `features/damage-analysis/DamageAnalysisPage.tsx` النموذج والسجل من `features/damage-analysis/OSMImport.tsx` حصراً للمهندس. تستخدم `features/map/MapPage.tsx` و`components/map/MapView.tsx` إشعار التحديث العام من `lib/mapUpdates.ts` لإعادة تحميل الأصول والطرق عند فتح الخريطة أو أثناء عرضها بتبويب آخر للحساب نفسه.
- بيانات الخريطة من [مساهمي OpenStreetMap](https://www.openstreetmap.org/copyright).

## استيراد التقسيمات الإدارية السورية

شغّل `python manage.py migrate` ثم `python manage.py import_pcodes` من مجلد الباك إند. يقرأ الأمر ملفات syr_admin1.geojson وsyr_admin2.geojson وsyr_admin3.geojson من المشروع الشقيق emaar-frontend/src/assets. يمكن تحديد مسار آخر بالخيار `--assets-dir`.

تحتوي النسخة المحلية v02 المؤرخة 2020-12-17 على 14 محافظة و62 منطقة و272 ناحية. رمز الوحدة هو admN_pcode، واسمها العربي admN_name1 والإنجليزي admN_name. يشير adm1_pcode في ملف المناطق إلى المحافظة ويشير adm2_pcode في ملف النواحي إلى المنطقة. المحافظات هي الجذور. يحفظ الأمر هندسة Polygon وMultiPolygon في geom بصيغة MultiPolygon بإسناد 4326.

يحدث الأمر السجلات على دفعات بحسب p_code مع الاحتفاظ بمعرفات UUID وعدم حذف السجلات الأخرى. إذا تعذر استيراد أحد المستويات يتراجع عن العملية بأكملها. يعيد `GET /api/geo/admin-boundaries/` الأسماء والرموز والمستوى ومعرّف الأب ورمزه دون نقل المضلعات الكبيرة إلى قوائم الاختيار. يقتصر `?level=1` على المحافظات، ويعيد `?parent=<uuid>` الأبناء المباشرين.
