from typing import Dict
from jinja2 import Template
import base64
import os


def _file_to_base64_text(path: str) -> Dict[str, str]:
	try:
		ext = os.path.splitext(path)[1].lower()
		with open(path, "rb") as f:
			data = f.read()
		b64 = base64.b64encode(data).decode("ascii")
		return {"ext": ext.lstrip('.'), "b64": b64}
	except Exception:
		return {"ext": "", "b64": ""}


def _generate_pymol_pml(features: Dict) -> str:
	wt = features.get("wt_structure_path", "")
	mut = features.get("mut_structure_path", "")
	chain = features.get("mut_chain", "")
	resid = features.get("mut_resid", "")
	from_to = features.get("mutation", "")
	resnum = ''.join([c for c in str(resid) if c.isdigit()])
	if not resnum:
		resnum = resid
	return f"""
# PyMOL script to visualize mutation impact (highlight mutant only)
reinitialize
load {wt}, WT
load {mut}, MUT
as cartoon, WT MUT
spectrum b, rainbow, WT
color gray70, MUT
super MUT, WT
select mutSiteMUT, (MUT and chain {chain} and resi {resnum})
show sticks, mutSiteMUT
color tv_red, mutSiteMUT
label mutSiteMUT, "MUT {from_to[-1:]}"
bg_color white
set ray_opaque_background, off
set antialias, 2
set ray_trace_mode, 1
set ray_shadow, off
orient WT
# ray 1200,900; png report.png, dpi=300
"""


_HTML_TMPL = Template(
	"""
	<!doctype html>
	<html>
	<head>
		<meta charset="utf-8">
		<title>Mutation Impact Report</title>
		<script src="https://unpkg.com/ngl@latest/dist/ngl.js"></script>
		<style>
			body { font-family: Arial, sans-serif; margin: 24px; }
			.header { margin-bottom: 16px; }
			.table { border-collapse: collapse; }
			.table th, .table td { border: 1px solid #ccc; padding: 6px 10px; }
			.warn { color: #b45309; background: #fff7ed; border: 1px solid #fed7aa; padding: 8px 10px; margin: 10px 0; }
			.small { color: #666; font-size: 12px; }
			.grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
			.viewer { width: 100%; height: 420px; border: 1px solid #ddd; }
			.actions { margin: 10px 0; }
		</style>
	</head>
	<body>
		<div class="header">
			<h2>Mutation Impact Report</h2>
			<div>Mutation: {{ features.mutation }}</div>
			<div class="actions">
				<a id="pymolLink" download="mutation_view.pml">Download PyMOL Script</a>
			</div>
		</div>
		{% if (features.rmsd == 0.0) and (features.delta_sasa == 0.0) and (features.delta_hbond_count == 0) %}
		<div class="warn">
			Structural features are all zero. This may indicate modeling or feature computation was not fully performed (e.g., no minimization, SASA fallback).
			<div class="small">Expected typical ranges: RMSD ~ 0.1–2.0 Å, ΔSASA can be ±100–1000 Å² total (per complex), ΔH-bonds varies 0–20 depending on context.
			Consider enabling minimization and installing freesasa for ΔSASA.</div>
		</div>
		{% endif %}
		<h3>3D Visualization</h3>
		<div class="grid">
			<div>
				<div>Wild-type</div>
				<div id="viewer-wt" class="viewer"></div>
			</div>
			<div>
				<div>Mutant</div>
				<div id="viewer-mut" class="viewer"></div>
			</div>
		</div>
		<script>
			(function(){
				var wt = {{ wt_text | tojson }};
				var mut = {{ mut_text | tojson }};
				var wtExt = {{ wt_ext | tojson }} || 'pdb';
				var mutExt = {{ mut_ext | tojson }} || 'pdb';
				var mutChain = {{ features.mut_chain | tojson }};
				var mutResid = {{ features.mut_resid | tojson }};
				var pymolText = {{ pymol_pml | tojson }};
				var fromAA = {{ features.mutation[:1] | tojson }};
				var toAA = {{ features.mutation[-1:] | tojson }};

				var pmlBlob = new Blob([pymolText], {type: 'text/x-pymol'});
				document.getElementById('pymolLink').href = URL.createObjectURL(pmlBlob);

				function b64ToText(b64){ try { return atob(b64); } catch(e){ return ''; } }
				function addSiteLabel(comp, chain, resid, text){
					var r = String(resid || '').trim();
					// Prefer full resid like "123A"; fallback to digits-only
					var m = r.match(/^(\d+)([A-Za-z]?)$/);
					var resToken = m ? (m[1] + (m[2] || '')) : (r.match(/\d+/) ? r.match(/\d+/)[0] : '');
					// Build selection with or without chain
					var sel = resToken ? ((chain ? (':' + chain + ' and ') : '') + 'resi ' + resToken) : '';
					if (!sel){
						// As a last resort, do nothing if we cannot infer the site
						return;
					}
					// Highlight the mutated residue prominently
					comp.addRepresentation('ball+stick', { sele: sel, color: 'red', multipleBond: true });
					comp.addRepresentation('spacefill', { sele: sel, color: 'red', opacity: 0.6 });
					// Emphasize local environment within 5 Å around the mutated residue
					var neighborSele = 'within 5 of (' + sel + ') and not (' + sel + ')';
					comp.addRepresentation('surface', { sele: neighborSele, opacity: 0.2, color: 'yellow', useWorker: false });
					// Label the site for clarity
					comp.addRepresentation('label', { sele: sel, color: 'black', labelType: 'format', labelFormat: text });
				}
				function loadBlob(stage, text, ext, isMutant){
					var blob = new Blob([text], {type: 'text/plain'});
					stage.loadFile(blob, { ext: ext }).then(function(o){
						if (isMutant) {
							o.addRepresentation('cartoon', { color: 'lightgray' });
							addSiteLabel(o, mutChain, mutResid, 'MUT ' + toAA);
						} else {
							o.addRepresentation('cartoon', { colorScheme: 'chainname' });
							// Do not highlight on WT view
						}
						stage.autoView();
					});
				}
				var stageWT = new NGL.Stage('viewer-wt', { backgroundColor: 'white' });
				var stageMUT = new NGL.Stage('viewer-mut', { backgroundColor: 'white' });
				loadBlob(stageWT, b64ToText(wt), wtExt, false);
				loadBlob(stageMUT, b64ToText(mut), mutExt, true);
			})();
		</script>

		<h3>Prediction</h3>
		<div>Label: <b>{{ prediction.label }}</b> (confidence: {{ '%.2f' % prediction.confidence }})
		{% if prediction.get('enhanced') %}
			<span style="color: #059669; font-weight: bold;">🎯 Enhanced</span>
		{% endif %}
		</div>
		{% if prediction.get('enhanced') %}
		<div style="background: #f0f9ff; border: 1px solid #0ea5e9; padding: 12px; margin: 8px 0; border-radius: 6px;">
			<h4 style="margin: 0 0 8px 0; color: #0369a1;">Confidence Analysis</h4>
			<p style="margin: 4px 0;"><strong>Feature Quality:</strong> {{ '%.1f' % (prediction.feature_quality * 100) }}%</p>
			<p style="margin: 4px 0;"><strong>Confidence Factors:</strong> {{ prediction.confidence_factors|length }}/6 active</p>
			<div style="margin: 8px 0;">
				{% for factor in prediction.confidence_factors %}
					<span style="background: #dbeafe; color: #1e40af; padding: 2px 6px; margin: 2px; border-radius: 4px; font-size: 12px;">+{{ '%.1f' % (factor * 100) }}%</span>
				{% endfor %}
			</div>
		</div>
		{% endif %}
		{% if severity %}
		<h3>Severity</h3>
		<div>Severity: <b>{{ severity.severity }}</b> (modes: {{ severity.modes | join(', ') }})</div>
		{% endif %}
		<h3>Features</h3>
		<table class="table">
			<tr><th>Feature</th><th>Value</th></tr>
			{% for key, value in features.items() %}
			<tr><td>{{ key }}</td><td>{{ value }}</td></tr>
			{% endfor %}
		</table>
	</body>
	</html>
	"""
)


def render_html_report(features: Dict, prediction: Dict, severity: Dict | None = None) -> str:
	wt = _file_to_base64_text(features.get("wt_structure_path", ""))
	mut = _file_to_base64_text(features.get("mut_structure_path", ""))
	pml = _generate_pymol_pml(features)
	return _HTML_TMPL.render(
		features=features,
		prediction=prediction,
		severity=severity,
		wt_text=wt.get("b64", ""),
		mut_text=mut.get("b64", ""),
		wt_ext=wt.get("ext", "pdb"),
		mut_ext=mut.get("ext", "pdb"),
		pymol_pml=pml,
	)
