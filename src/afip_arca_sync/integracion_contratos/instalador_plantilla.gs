/**
 * INTEGRACION CONTRATOS LPG MACONDO - Instalador y funciones operativas.
 * Reglas __VERSION__. Generado por afip_arca_sync.integracion_contratos.instalador (no editar a mano:
 * regenerar con `python -m afip_arca_sync.integracion_contratos`).
 *
 * Uso:
 *   1. Abrir el Google Sheet destino > Extensiones > Apps Script.
 *   2. Pegar este archivo completo (reemplazando el contenido de Codigo.gs) y guardar.
 *   3. Ejecutar instalarIntegracion() y aceptar los permisos.
 *   4. Volver a la planilla y seguir la hoja LEEME (Permitir acceso a las fuentes).
 *
 * El instalador solo escribe en la planilla activa. Las fuentes (CEREALES MACONDO,
 * CONTRATOS 2026 MACONDO, cpe_lpg_lsg_macondo_auto) se leen con IMPORTRANGE y nunca se modifican.
 */

var SPEC = /*__SPEC__*/null;

var HOJAS_EDITABLES = ['CONTRATOS_MAESTRO', 'EVENTOS_CONTRATO', 'OPERACIONES_PUNTUALES', 'DECISIONES_LPG',
  'EQUIVALENCIAS_CONTRATOS', 'ALIAS_CONTRAPARTES', 'MAESTRO_CONTRAPARTES', 'DICCIONARIO_GRANOS', 'PARAMETROS'];

function onOpen() {
  SpreadsheetApp.getUi().createMenu('Macondo')
    .addItem('Congelar maestro de contratos', 'congelarMaestro')
    .addItem('Incorporar contratos nuevos de CEREALES', 'incorporarContratosNuevos')
    .addItem('Guardar corte de proyeccion', 'guardarCorteProyeccion')
    .addSeparator()
    .addItem('Activar bitacora de ediciones', 'activarAuditoria')
    .addItem('Proteger hojas calculadas', 'protegerHojasCalculadas')
    .addSeparator()
    .addItem('Reinstalar estructura (borra todo)', 'instalarIntegracion')
    .addToUi();
}

/* ------------------------------------------------------------------ */
/* Instalacion                                                         */
/* ------------------------------------------------------------------ */

function instalarIntegracion() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var ui = null;
  try { ui = SpreadsheetApp.getUi(); } catch (e) { ui = null; }
  var existentes = ss.getSheets().map(function (s) { return s.getName(); });
  var choca = SPEC.hojas.some(function (h) { return existentes.indexOf(h.nombre) >= 0; });
  if (choca && ui) {
    var r = ui.alert('Reinstalar', 'La planilla ya tiene hojas de la integracion. Se borraran y se volveran a crear ' +
      '(los datos cargados a mano en ellas se pierden). ¿Continuar?', ui.ButtonSet.YES_NO);
    if (r !== ui.Button.YES) return;
  }
  ss.getNamedRanges().forEach(function (n) { n.remove(); });

  // 1. Hojas en orden, vacias y con el tamano necesario
  var tmp = ss.insertSheet('__tmp_instalacion__');
  ss.getSheets().forEach(function (s) { if (s.getName() !== '__tmp_instalacion__') ss.deleteSheet(s); });
  SPEC.hojas.forEach(function (h, i) {
    var sh = ss.insertSheet(h.nombre, i);
    asegurarTamano_(sh, h.filas, h.columnas);
  });
  ss.deleteSheet(tmp);

  // 2. Rangos con nombre (las formulas los usan)
  Object.keys(SPEC.nombres).forEach(function (n) {
    ss.setNamedRange(n, ss.getRange(SPEC.nombres[n]));
  });

  // 3. Formatos, anchos y estilos antes de los valores (los ID se guardan como texto)
  SPEC.hojas.forEach(function (h) {
    var sh = ss.getSheetByName(h.nombre);
    sh.getRange(1, 1, sh.getMaxRows(), sh.getMaxColumns()).setFontFamily('Arial').setFontSize(10);
    Object.keys(h.formatosCol).forEach(function (l) {
      sh.getRange(l + ':' + l).setNumberFormat(h.formatosCol[l]);
    });
    Object.keys(h.anchos).forEach(function (l) {
      sh.setColumnWidth(columna_(l), Math.max(30, Math.min(h.anchos[l], 600)));
    });
    Object.keys(h.alturas).forEach(function (f) { sh.setRowHeight(Number(f), Number(h.alturas[f]) * 1.33); });
    h.celdas.forEach(function (c) {
      if (c.length < 4) return;
      var st = SPEC.estilos[c[3]];
      var rg = sh.getRange(c[0], c[1]);
      if (st.nf) rg.setNumberFormat(st.nf);
      if (st.b) rg.setFontWeight('bold');
      if (st.i) rg.setFontStyle('italic');
      if (st.fc) rg.setFontColor(st.fc);
      if (st.bg) rg.setBackground(st.bg);
      if (st.sz) rg.setFontSize(st.sz);
      if (st.w) rg.setWrap(true);
      if (st.ha) rg.setHorizontalAlignment(st.ha);
      if (st.va) rg.setVerticalAlignment(st.va);
    });
  });
  SpreadsheetApp.flush();

  // 4. Datos tipeados y luego formulas
  SPEC.hojas.forEach(function (h) {
    var sh = ss.getSheetByName(h.nombre);
    escribirCeldas_(sh, h.celdas.filter(function (c) { return c[2] !== null && !esFormula_(c[2]); }));
  });
  SpreadsheetApp.flush();
  SPEC.hojas.forEach(function (h) {
    var sh = ss.getSheetByName(h.nombre);
    h.celdas.forEach(function (c) {
      if (c[2] !== null && esFormula_(c[2])) sh.getRange(c[0], c[1]).setFormula(c[2]);
    });
  });

  // 5. Validaciones, formatos condicionales, paneles inmovilizados
  SPEC.hojas.forEach(function (h) {
    var sh = ss.getSheetByName(h.nombre);
    h.validaciones.forEach(function (v) {
      var regla = SpreadsheetApp.newDataValidation().requireValueInList(v.v, true).setAllowInvalid(false).build();
      sh.getRange(v.r).setDataValidation(regla);
    });
    var reglas = h.condicionales.map(function (c) {
      var b = SpreadsheetApp.newConditionalFormatRule().whenTextEqualTo(c.eq).setRanges([sh.getRange(c.r)]);
      if (c.bg) b.setBackground(c.bg);
      return b.build();
    });
    if (reglas.length) sh.setConditionalFormatRules(reglas);
    if (h.congelar) {
      sh.setFrozenRows(h.congelar[0]);
      sh.setFrozenColumns(h.congelar[1]);
    }
  });
  ss.setActiveSheet(ss.getSheetByName('LEEME'));
  registrarAuditoria_('INSTALACION', '(todas)', '', '', 'Instalador ' + SPEC.version, '');
  if (ui) ui.alert('Instalacion terminada', 'Siga la hoja LEEME: primero "Permitir acceso" a las tres fuentes en las celdas que muestren #REF!.', ui.ButtonSet.OK);
}

function asegurarTamano_(sh, filas, columnas) {
  if (sh.getMaxRows() < filas) sh.insertRowsAfter(sh.getMaxRows(), filas - sh.getMaxRows());
  if (sh.getMaxColumns() < columnas) sh.insertColumnsAfter(sh.getMaxColumns(), columnas - sh.getMaxColumns());
}

function escribirCeldas_(sh, celdas) {
  // Agrupa celdas contiguas por fila para escribir en bloques
  var porFila = {};
  celdas.forEach(function (c) { (porFila[c[0]] = porFila[c[0]] || []).push(c); });
  Object.keys(porFila).forEach(function (f) {
    var fila = porFila[f].sort(function (a, b) { return a[1] - b[1]; });
    var i = 0;
    while (i < fila.length) {
      var j = i;
      while (j + 1 < fila.length && fila[j + 1][1] === fila[j][1] + 1) j++;
      var vals = [];
      for (var k = i; k <= j; k++) vals.push(valor_(fila[k][2]));
      sh.getRange(Number(f), fila[i][1], 1, vals.length).setValues([vals]);
      i = j + 1;
    }
  });
}

function valor_(v) {
  if (v && typeof v === 'object' && v.d) {
    var p = v.d.split('-');
    return new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]));
  }
  return v;
}

function esFormula_(v) { return typeof v === 'string' && v.charAt(0) === '='; }

function columna_(letras) {
  var n = 0;
  for (var i = 0; i < letras.length; i++) n = n * 26 + (letras.charCodeAt(i) - 64);
  return n;
}

/* ------------------------------------------------------------------ */
/* Operacion                                                           */
/* ------------------------------------------------------------------ */

var COLS_MAESTRO = 26; // A:Z = datos del contrato

/** Reemplaza la formula de CONTRATOS_MAESTRO!A2 por valores: desde ahi los contratos no cambian aunque cambie CEREALES. */
function congelarMaestro() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var sh = ss.getSheetByName('CONTRATOS_MAESTRO');
  if (!esFormula_(sh.getRange('A2').getFormula())) {
    aviso_('El maestro ya esta congelado. Para sumar contratos use "Incorporar contratos nuevos de CEREALES".');
    return;
  }
  var ultima = ultimaFilaConDato_(sh, 1);
  if (ultima < 2) { aviso_('El maestro esta vacio: verifique el acceso a CEREALES MACONDO (STG_CONTRATOS).'); return; }
  var rango = sh.getRange(2, 1, ultima - 1, COLS_MAESTRO);
  var valores = rango.getValues();
  rango.clearContent();
  rango.setValues(valores);
  registrarAuditoria_('CONGELAR_MAESTRO', 'CONTRATOS_MAESTRO', 'A2:Z' + ultima, '', (ultima - 1) + ' contratos congelados', 'menu Macondo');
  aviso_('Maestro congelado: ' + (ultima - 1) + ' contratos.');
}

/** Agrega al maestro congelado los contratos de STG_CONTRATOS cuya CLAVE_CARGA todavia no existe, con ID nuevo. */
function incorporarContratosNuevos() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var cm = ss.getSheetByName('CONTRATOS_MAESTRO');
  if (esFormula_(cm.getRange('A2').getFormula())) { aviso_('Primero congele el maestro.'); return; }
  var stg = ss.getSheetByName('STG_CONTRATOS');
  var ultCm = ultimaFilaConDato_(cm, 1);
  var datosCm = cm.getRange(2, 1, Math.max(ultCm - 1, 1), COLS_MAESTRO).getValues();
  var claves = {};
  var maxId = 0;
  datosCm.forEach(function (r) {
    if (r[25]) claves[r[25]] = true;
    var m = String(r[0]).match(/(\d+)$/);
    if (m) maxId = Math.max(maxId, Number(m[1]));
  });
  var ultStg = ultimaFilaConDato_(stg, 1);
  if (ultStg < 2) { aviso_('STG_CONTRATOS esta vacio.'); return; }
  var nuevos = stg.getRange(2, 1, ultStg - 1, COLS_MAESTRO).getValues().filter(function (r) { return r[0] && !claves[r[25]]; });
  if (!nuevos.length) { aviso_('No hay contratos nuevos.'); return; }
  nuevos.forEach(function (r) {
    maxId++;
    r[0] = 'CTR-' + ('0000' + maxId).slice(-4);
    r[23] = Utilities.formatDate(new Date(), 'America/Argentina/Buenos_Aires', 'yyyy-MM-dd');
    r[24] = Session.getActiveUser().getEmail() || 'menu Macondo';
  });
  cm.getRange(ultCm + 1, 1, nuevos.length, COLS_MAESTRO).setValues(nuevos);
  registrarAuditoria_('ALTA_CONTRATOS', 'CONTRATOS_MAESTRO', 'filas ' + (ultCm + 1) + '-' + (ultCm + nuevos.length), '',
    nuevos.map(function (r) { return r[0] + ' ' + r[1]; }).join(', '), 'menu Macondo');
  aviso_(nuevos.length + ' contratos incorporados. Revise ALERTAS y apruebe los alias o eventos que falten.');
}

/** Copia REPROGRAMACION_MENSUAL (valores) a HIST_PROYECCION con version y fecha de corte. */
function guardarCorteProyeccion() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var rep = ss.getSheetByName('REPROGRAMACION_MENSUAL');
  var hist = ss.getSheetByName('HIST_PROYECCION');
  var ult = ultimaFilaConDato_(rep, 1);
  if (ult < 2) { aviso_('REPROGRAMACION_MENSUAL esta vacia.'); return; }
  var ncol = rep.getLastColumn();
  var datos = rep.getRange(2, 1, ult - 1, ncol).getValues();
  var corte = ss.getRangeByName('P_FECHA_CORTE').getValue();
  var version = 'CORTE-' + Utilities.formatDate(new Date(corte), 'America/Argentina/Buenos_Aires', 'yyyy-MM-dd') + '-' +
    Utilities.formatDate(new Date(), 'America/Argentina/Buenos_Aires', 'HHmmss');
  var ahora = new Date();
  var usuario = Session.getActiveUser().getEmail() || '';
  var filas = datos.map(function (r) { return [version, corte, ahora, usuario].concat(r); });
  var desde = ultimaFilaConDato_(hist, 1) + 1;
  asegurarTamano_(hist, desde + filas.length, filas[0].length);
  hist.getRange(desde, 1, filas.length, filas[0].length).setValues(filas);
  registrarAuditoria_('GUARDAR_CORTE', 'HIST_PROYECCION', 'filas ' + desde + '-' + (desde + filas.length - 1), '', version, 'menu Macondo');
  aviso_('Corte ' + version + ' guardado (' + filas.length + ' filas).');
}

/** Crea el activador que registra en AUDITORIA cada edicion de las tablas mantenidas por personas. */
function activarAuditoria() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'registrarEdicion') ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('registrarEdicion').forSpreadsheet(ss).onEdit().create();
  aviso_('Bitacora activada: las ediciones en ' + HOJAS_EDITABLES.join(', ') + ' quedan en AUDITORIA.');
}

function registrarEdicion(e) {
  if (!e || !e.range) return;
  var hoja = e.range.getSheet().getName();
  if (HOJAS_EDITABLES.indexOf(hoja) < 0) return;
  var id = e.range.getSheet().getRange(e.range.getRow(), 1).getDisplayValue();
  var nuevo = e.range.getNumRows() * e.range.getNumColumns() > 1 ? '(rango de ' + e.range.getNumRows() + 'x' + e.range.getNumColumns() + ')' : e.value;
  registrarAuditoria_('EDICION', hoja, e.range.getA1Notation(), e.oldValue === undefined ? '' : e.oldValue,
    nuevo === undefined ? '' : nuevo, id);
}

function registrarAuditoria_(accion, hoja, celda, anterior, nuevo, idRegistro) {
  var sh = SpreadsheetApp.getActiveSpreadsheet().getSheetByName('AUDITORIA');
  if (!sh) return;
  var usuario = '';
  try { usuario = Session.getActiveUser().getEmail(); } catch (err) { usuario = ''; }
  sh.appendRow([new Date(), usuario, hoja, celda, idRegistro, accion, anterior, nuevo, '', 'Apps Script']);
}

/** Protecciones de advertencia en hojas calculadas (no bloquean, avisan antes de editar). */
function protegerHojasCalculadas() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var n = 0;
  ss.getSheets().forEach(function (sh) {
    if (HOJAS_EDITABLES.indexOf(sh.getName()) >= 0 || sh.getName() === 'LEEME') return;
    sh.getProtections(SpreadsheetApp.ProtectionType.SHEET).forEach(function (p) { p.remove(); });
    sh.protect().setDescription('Hoja calculada: no editar').setWarningOnly(true);
    n++;
  });
  // En CONTRATOS_MAESTRO solo se protegen las columnas calculadas (AA en adelante)
  var cm = ss.getSheetByName('CONTRATOS_MAESTRO');
  cm.getRange(1, COLS_MAESTRO + 1, cm.getMaxRows(), cm.getMaxColumns() - COLS_MAESTRO).protect()
    .setDescription('Columnas calculadas del maestro').setWarningOnly(true);
  aviso_(n + ' hojas calculadas protegidas con advertencia.');
}

function ultimaFilaConDato_(sh, col) {
  var vals = sh.getRange(1, col, sh.getLastRow() || 1, 1).getValues();
  for (var i = vals.length - 1; i >= 0; i--) if (vals[i][0] !== '' && vals[i][0] !== null) return i + 1;
  return 0;
}

function aviso_(msg) {
  try { SpreadsheetApp.getUi().alert(msg); } catch (e) { Logger.log(msg); }
}
