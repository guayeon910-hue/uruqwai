-- =============================================================================
-- UY 전용 보조 테이블 (Supabase SQL Editor에서 한 번 실행)
-- team_schema.md의 products/sources 등 공통 테이블은 이미 생성된 상태
-- =============================================================================

-- 1. 우루과이 약가 수집 결과 (팀 공통 6컬럼 + UY 확장)
create table if not exists uy_pricing (
  -- 팀 공통 6컬럼 (변경 금지)
  id                  uuid primary key default gen_random_uuid(),
  country             text not null default 'UY' check (country = 'UY'),
  product_id          text,
  product_key         text not null default '',
  market_segment      text check (market_segment in ('public', 'private')),
  fob_estimated_usd   decimal(12,4),
  confidence          decimal(3,2) check (confidence between 0.0 and 1.0),
  crawled_at          timestamptz not null default now(),

  -- UY 확장 컬럼
  inn_name            text not null,
  brand_name          text,
  source_site         text check (source_site in
    ('sice', 'farmashop', 'farmauy', 'sanroque', 'rex', 'orpm', 'msp',
     'farmacity', 'eltunel', 'antartida')),
  raw_price_uyu       decimal(12,2),
  package_size        int,
  price_per_unit_uyu  decimal(10,4),
  -- 환경변수 UY_VAT_PHARMA_PCT 우선, 기본 10%
  vat_rate            decimal(4,3) default 0.100,
  pharmacy_margin     decimal(4,3),
  farmacard_price_uyu decimal(12,2),
  source_url          text not null default '',
  raw_text            text,
  strength_mg         decimal(10,3),
  dosage_form         text,
  manufacturer        text
);

-- Existing installs may have the older source_site check or no product_key/country.
alter table if exists uy_pricing add column if not exists country text not null default 'UY';
alter table if exists uy_pricing add column if not exists product_key text not null default '';
alter table if exists uy_pricing alter column product_key set default '';
update uy_pricing set product_key = '' where product_key is null;
alter table if exists uy_pricing alter column product_key set not null;
alter table if exists uy_pricing alter column product_id type text using product_id::text;
alter table if exists uy_pricing alter column source_url set default '';
update uy_pricing set source_url = '' where source_url is null;
alter table if exists uy_pricing alter column source_url set not null;

do $$
declare
  constraint_name text;
begin
  select conname into constraint_name
  from pg_constraint
  where conrelid = 'uy_pricing'::regclass
    and conname like '%source_site%check%'
  limit 1;
  if constraint_name is not null then
    execute format('alter table uy_pricing drop constraint %I', constraint_name);
  end if;
end $$;

do $$
begin
  if not exists (
    select 1 from pg_constraint
    where conrelid = 'uy_pricing'::regclass
      and conname = 'uy_pricing_country_check'
  ) then
    alter table uy_pricing
      add constraint uy_pricing_country_check check (country = 'UY');
  end if;
end $$;

do $$
begin
  if not exists (
    select 1 from pg_constraint
    where conrelid = 'uy_pricing'::regclass
      and conname = 'uy_pricing_source_site_check'
  ) then
    alter table uy_pricing
      add constraint uy_pricing_source_site_check check (
        source_site in (
          'sice', 'farmashop', 'farmauy', 'sanroque', 'rex', 'orpm', 'msp',
          'farmacity', 'eltunel', 'antartida'
        )
      );
  end if;
end $$;

drop index if exists uq_uy_pricing_source;
create unique index if not exists uq_uy_pricing_source
  on uy_pricing(country, product_key, source_site, source_url, inn_name);

-- 2. 품목별 분석 컨텍스트
create table if not exists uy_product_context (
  id                    uuid primary key default gen_random_uuid(),
  product_id            text not null unique,
  competitor_count      int default 0,
  prescription_only     boolean default true,
  pdf_snippets          jsonb default '[]'::jsonb,
  brochure_snippets     jsonb default '[]'::jsonb,
  regulatory_summary    text default '',
  msp_registered        boolean default false,
  bpum_registered       boolean default false,
  built_at              timestamptz not null default now(),
  updated_at            timestamptz not null default now()
);

-- 3. 인도네시아 AHP 파트너 매칭 결과
create table if not exists indonesia_ahp_partners (
  id              uuid primary key default gen_random_uuid(),
  company_name    text not null unique,
  rank            int,
  psi_score       decimal(5,3),
  cardio_score    decimal(5,3),
  market_score    decimal(5,3),
  intl_score      decimal(5,3),
  has_ir_product  boolean default false,
  pitch_strategy  text check (pitch_strategy in ('direct', 'line_extension')),
  email           text,
  phone           text,
  headquarters    text,
  key_products    jsonb default '[]'::jsonb,
  notes           text,
  scored_at       timestamptz not null default now()
);

-- 4. 시장조사 대상 (UY 및 인도네시아)
create table if not exists uy_market_targets (
  id            bigserial primary key,
  country       text,
  product_name  text,
  inn_name      text,
  notes         text,
  priority      int,
  raw_payload   jsonb,
  created_at    timestamptz not null default now()
);

-- =============================================================================
-- 5. 팀 공통 테이블: uruguay (팀 헌법 공통 6컬럼 + UY 확장)
--    팀 공통 8개 제품 UUID 기준으로 insert
--    product_id 값 (절대 재생성 금지):
--      Rosumeg Combigel:   2504d79b-c2ce-4660-9ea7-5576c8bb755f
--      Atmeg Combigel:     859e60f9-8544-43b3-a6a0-f6c7529847eb
--      Ciloduo:            fcae4399-aa80-4318-ad55-89d6401c10a9
--      Gastiin CR:         24738c3b-3a5b-40a9-9e8e-889ec075b453
--      Omethyl Cutielet:   f88b87b8-c0ab-4f6e-ba34-e9330d1d4e18
--      Sereterol Activair: 014fd4d2-dc66-4fc1-8d4f-59695183387f
--      Gadvoa Inj:         895f49ae-6ce3-44a3-93bd-bb77e027ba59
--      Hydrine:            bdfc9883-6040-438a-8e7a-df01f1230682
-- =============================================================================
create table if not exists uruguay (
  -- ⭐ 팀 공통 6컬럼 (절대 변경 금지 — 팀 헌법)
  id                  uuid primary key default gen_random_uuid(),
  product_id          uuid not null,
  market_segment      text not null check (market_segment in ('public', 'private', 'default')),
  fob_estimated_usd   decimal(12,4),              -- 2공정 결과물 (1공정 때는 NULL)
  confidence          decimal(3,2) check (confidence between 0.0 and 1.0),
  crawled_at          timestamptz not null default now(),

  -- 🎨 UY 자유 컬럼 (현지 시장 구조에 맞게)
  inn_name            text,
  brand_name          text,
  raw_price_uyu       decimal(12,2),              -- 현지 소매가 (UYU)
  price_per_unit_uyu  decimal(10,4),              -- 단위당 가격
  currency            text default 'UYU',
  exchange_rate_usd   decimal(10,6),              -- UYU/USD 환율
  tariff_rate         decimal(4,3) default 0.000, -- 관세율 (FTA 적용 시 0)
  vat_rate            decimal(4,3) default 0.100, -- 의약품 부가세 10%
  wholesale_margin    decimal(4,3),
  retail_margin       decimal(4,3),
  source_site         text,
  source_url          text,
  raw_text            text
);

-- 팀 공통 테이블 인덱스
create index if not exists idx_uruguay_product    on uruguay(product_id);
create index if not exists idx_uruguay_segment    on uruguay(market_segment);
create index if not exists idx_uruguay_crawled    on uruguay(crawled_at desc);

-- RLS 비활성화 (프로젝트 공통 정책)
alter table if exists uruguay disable row level security;

-- =============================================================================
-- 인덱스
-- =============================================================================
create index if not exists idx_uy_pricing_inn        on uy_pricing(inn_name);
create index if not exists idx_uy_pricing_segment    on uy_pricing(market_segment);
create index if not exists idx_uy_pricing_source     on uy_pricing(source_site);
create index if not exists idx_uy_pricing_crawled    on uy_pricing(crawled_at desc);
create index if not exists idx_uy_pricing_country    on uy_pricing(country);
create index if not exists idx_uy_pricing_product_key on uy_pricing(product_key);
create index if not exists idx_uy_ctx_pid            on uy_product_context(product_id);
create index if not exists idx_ahp_rank              on indonesia_ahp_partners(rank);
create index if not exists idx_uy_targets_country    on uy_market_targets(country);
