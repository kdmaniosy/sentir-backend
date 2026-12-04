-- =====================================================================
-- SENTIR · Esquema de base de datos (Supabase / PostgreSQL)
--
-- Pégalo completo en Supabase > SQL Editor > New query > Run.
-- Es seguro correrlo más de una vez (usa IF NOT EXISTS).
--
-- Cada tabla pertenece a UNA sola API. Por eso NO hay llaves foráneas entre
-- tablas de APIs distintas: esas referencias (id_admin, id_centro, id_recurso,
-- id_donante...) las valida cada API por HTTP contra la API dueña del dato.
--
--   api-usuarios    -> usuarios
--   api-centros     -> centros
--   api-donaciones  -> donaciones, donacion_items
--   api-entregas    -> entregas, entrega_items
--   api-inventario  -> recursos, centro_recurso_minimo, ajustes_inventario
-- =====================================================================


-- ---------------------------------------------------------------------
-- api-usuarios
-- El id del usuario es el mismo que otros servicios llaman id_superadmin,
-- id_admin o id_donante, según su rol.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS usuarios (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre      TEXT        NOT NULL,
    correo      TEXT        NOT NULL UNIQUE,            -- siempre en minúsculas
    clave_hash  TEXT        NOT NULL,                   -- PBKDF2, nunca la clave en claro
    rol         TEXT        NOT NULL CHECK (rol IN ('superadmin', 'admin', 'donante')),
    creado_en   TIMESTAMPTZ NOT NULL DEFAULT now()
);


-- ---------------------------------------------------------------------
-- api-centros
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS centros (
    id_centro         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    codigo            TEXT        NOT NULL UNIQUE,      -- OC-001
    id_admin          BIGINT      NOT NULL UNIQUE,      -- un admin administra un solo centro
    id_superadmin     BIGINT      NOT NULL,
    nombre            TEXT        NOT NULL,
    estado            TEXT        NOT NULL DEFAULT 'activo' CHECK (estado IN ('activo', 'inactivo')),
    direccion         TEXT        NOT NULL,
    municipio         TEXT        NOT NULL,
    departamento      TEXT        NOT NULL,
    horario_atencion  TEXT,
    telefono          TEXT,
    correo            TEXT,
    latitud           NUMERIC(9, 6) NOT NULL CHECK (latitud  BETWEEN  -90 AND  90),
    longitud          NUMERIC(9, 6) NOT NULL CHECK (longitud BETWEEN -180 AND 180),
    creado_en         TIMESTAMPTZ NOT NULL DEFAULT now(),
    actualizado_en    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_centros_departamento ON centros (departamento);


-- ---------------------------------------------------------------------
-- api-donaciones
-- Una donación no tiene estado: al registrarse queda recibida y suma al inventario.
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS donaciones (
    id_donacion    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_centro      BIGINT      NOT NULL,
    id_donante     BIGINT      NOT NULL,
    recibido_por   BIGINT      NOT NULL,                -- id del admin del centro al registrar
    observaciones  TEXT,
    fecha          DATE        NOT NULL,                -- hora de Colombia (la pone el servidor)
    hora           TIME        NOT NULL,
    creado_en      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_donaciones_centro  ON donaciones (id_centro, fecha);
CREATE INDEX IF NOT EXISTS idx_donaciones_donante ON donaciones (id_donante);

CREATE TABLE IF NOT EXISTS donacion_items (
    id_item      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_donacion  BIGINT      NOT NULL REFERENCES donaciones (id_donacion) ON DELETE CASCADE,
    id_recurso   BIGINT      NOT NULL,
    cantidad     INTEGER     NOT NULL CHECK (cantidad > 0),
    creado_en    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (id_donacion, id_recurso)
);


-- ---------------------------------------------------------------------
-- api-entregas
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS entregas (
    id_entrega         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_centro          BIGINT      NOT NULL,
    tipo_destinatario  TEXT        NOT NULL CHECK (tipo_destinatario IN
                           ('organizacion_comunitaria', 'familia', 'institucion', 'persona_natural', 'otro')),
    destinatario       TEXT        NOT NULL,
    contacto           TEXT,
    telefono           TEXT,
    motivo             TEXT        NOT NULL,
    registrado_por     BIGINT      NOT NULL,            -- id del admin que la registró
    fecha              DATE        NOT NULL,
    hora               TIME        NOT NULL,
    creado_en          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_entregas_centro ON entregas (id_centro, fecha);

CREATE TABLE IF NOT EXISTS entrega_items (
    id_item     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_entrega  BIGINT      NOT NULL REFERENCES entregas (id_entrega) ON DELETE CASCADE,
    id_recurso  BIGINT      NOT NULL,
    cantidad    INTEGER     NOT NULL CHECK (cantidad > 0),
    creado_en   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (id_entrega, id_recurso)
);


-- ---------------------------------------------------------------------
-- api-inventario
-- Las existencias NO se guardan: se calculan como
--   donaciones - entregas + ajustes
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS recursos (
    id_recurso  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nombre      TEXT        NOT NULL UNIQUE,
    categoria   TEXT        NOT NULL,                   -- Alimentos, Higiene, Abrigo...
    unidad      TEXT        NOT NULL,                   -- kg, L, ud, kits...
    creado_en   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS centro_recurso_minimo (
    id               BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_centro        BIGINT      NOT NULL,
    id_recurso       BIGINT      NOT NULL REFERENCES recursos (id_recurso),
    cantidad_minima  INTEGER     NOT NULL CHECK (cantidad_minima >= 0),
    creado_en        TIMESTAMPTZ NOT NULL DEFAULT now(),
    actualizado_en   TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (id_centro, id_recurso)                      -- necesario para el upsert
);

CREATE TABLE IF NOT EXISTS ajustes_inventario (
    id_ajuste   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    id_centro   BIGINT      NOT NULL,
    id_recurso  BIGINT      NOT NULL REFERENCES recursos (id_recurso),
    tipo        TEXT        NOT NULL CHECK (tipo IN ('conteo_fisico')),
    cantidad    INTEGER     NOT NULL CHECK (cantidad <> 0),   -- con signo: -2 = faltan 2
    motivo      TEXT        NOT NULL,
    id_admin    BIGINT      NOT NULL,
    fecha       DATE        NOT NULL,
    hora        TIME        NOT NULL,
    creado_en   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_ajustes_centro ON ajustes_inventario (id_centro, id_recurso);

-- Catálogo inicial de recursos
INSERT INTO recursos (nombre, categoria, unidad) VALUES
    ('Arroz',        'Alimentos', 'kg'),
    ('Leche',        'Alimentos', 'L'),
    ('Jabón',        'Higiene',   'ud'),
    ('Kits de aseo', 'Higiene',   'kits'),
    ('Mantas',       'Abrigo',    'ud')
ON CONFLICT (nombre) DO NOTHING;


-- ---------------------------------------------------------------------
-- Seguridad
-- Las APIs entran con la llave `service_role` (secret), que se salta RLS.
-- Se activa RLS sin políticas para que la llave `anon` (pública) NO pueda
-- leer ni escribir nada directamente en estas tablas.
-- ---------------------------------------------------------------------
ALTER TABLE usuarios               ENABLE ROW LEVEL SECURITY;
ALTER TABLE centros                ENABLE ROW LEVEL SECURITY;
ALTER TABLE donaciones             ENABLE ROW LEVEL SECURITY;
ALTER TABLE donacion_items         ENABLE ROW LEVEL SECURITY;
ALTER TABLE entregas               ENABLE ROW LEVEL SECURITY;
ALTER TABLE entrega_items          ENABLE ROW LEVEL SECURITY;
ALTER TABLE recursos               ENABLE ROW LEVEL SECURITY;
ALTER TABLE centro_recurso_minimo  ENABLE ROW LEVEL SECURITY;
ALTER TABLE ajustes_inventario     ENABLE ROW LEVEL SECURITY;
