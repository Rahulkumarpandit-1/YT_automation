import {camAt} from '../camera/camera';
for (const t of process.argv.slice(2).map(Number)) { const c = camAt(t); console.log(t.toFixed(2), c.key, 'cam', c.p.toArray().map((v) => v.toFixed(1)).join(','), 'anchor', c.anchor.toArray().map((v) => v.toFixed(1)).join(','), 'd', c.p.distanceTo(c.anchor).toFixed(1), 'fov', c.fov.toFixed(0)); }
