"""Pasa por el validador público de libros registro de la AEAT (no pide identificarse ni presenta nada) los .xlsx de una carpeta, por
ejemplo la de scripts/casos_para_sede.py. Las fechas posteriores a hoy se ponen a hoy en una copia, solo para validar: la AEAT no
admite libros con fechas futuras y los casos son de todo el año.

    .venv/bin/python scripts/validar_libros_aeat.py CARPETA

Solo para datos inventados: lo que se valida sale del ordenador."""
import base64, datetime, glob, json, os, sys, tempfile, urllib.parse, urllib.request
import openpyxl
hoy = datetime.datetime.combine(datetime.date.today(), datetime.time())
for f in sorted(glob.glob(sys.argv[1] + '/**/*.xlsx', recursive=True)):
    wb = openpyxl.load_workbook(f)
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, datetime.datetime) and c.value > hoy:
                    c.value = hoy
    tmp = tempfile.mktemp(suffix='.xlsx'); wb.save(tmp)
    datos = urllib.parse.urlencode({'EJER': '2026', 'FIC': base64.b64encode(open(tmp, 'rb').read()).decode()}).encode()
    os.unlink(tmp)
    r = urllib.request.Request('https://www2.agenciatributaria.gob.es/wlpl/PACM-SERV/ServletValidarLLRSI', data=datos,
                               headers={'Content-Type': 'application/x-www-form-urlencoded', 'User-Agent': 'Mozilla/5.0'})
    j = json.loads(urllib.request.urlopen(r, timeout=60).read().decode('utf-8', 'replace'))
    print('==', os.path.relpath(f, sys.argv[1]), 'válido' if j['resultado'].get('valido') else 'NO VÁLIDO')
    for k in ('errores', 'avisos'):
        for x in (j.get(k) or [])[:6]:
            print('  ', k, ':', x)
