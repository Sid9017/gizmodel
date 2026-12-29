//! Bake an aligned static GLB pair, or flatten an untextured Sculta assembly.
use hullyeah_core::{
    bake::bake_pbr_maps,
    io::{export_glb, parse_glb},
    math::Vec3,
    mesh::{AssetState, Mesh},
    repair::weld,
};
use std::{env, fs, io::Write, path::Path, time::Instant};
mod atlas;

fn load(path: &str) -> Result<Mesh, String> {
    let bytes = fs::read(path).map_err(|e| format!("{path}: {e}"))?;
    parse_glb(&bytes, "gizmodel").map_err(|e| format!("{path}: {e}"))
}

// Match gizmodel's historical coordinate convention. Both meshes must use the HIGH mesh's
// original bounds, since decimation can move the extreme points.
fn normalize(high: &mut Mesh, low: Option<&mut Mesh>) {
    let bb = high.aabb();
    let s = bb.size();
    let scale = 2.0 / s.x.max(s.y).max(s.z).max(1e-6);
    let c = bb.center();
    let origin = Vec3::new(c.x, c.y, bb.min.z);
    for mesh in std::iter::once(high).chain(low) {
        for v in &mut mesh.verts {
            *v = (*v - origin) * scale;
        }
    }
}

fn run() -> Result<(), String> {
    let mut args: Vec<_> = env::args().skip(1).collect();
    let size = if args.first().is_some_and(|arg| arg == "--bake-size") {
        let n = args
            .get(1)
            .and_then(|v| v.parse::<u32>().ok())
            .filter(|n| (64..=2048).contains(n))
            .ok_or("--bake-size expects 64..2048")?;
        args.drain(..2);
        n
    } else {
        1024
    };
    let (mode, high_path, low_path, output) = match args.as_slice() {
        [mode, src, out] if mode == "assembly" => (mode, src, None, out),
        [mode, src, low, out] if matches!(mode.as_str(), "pair" | "normalized-low" | "sculta") => {
            (mode, src, Some(low), out)
        }
        _ => return Err(
            "usage: gizmodel-pbr [--bake-size N] {pair|normalized-low|sculta} HIGH LOW OUT | assembly SOURCE OUT"
                .into(),
        ),
    };
    if Path::new(output).exists() {
        return Err(format!("output already exists: {output}"));
    }
    let start = Instant::now();
    let mut high = load(high_path)?;
    let mut target = low_path.map(|p| load(p)).transpose()?;
    let textured = high
        .materials
        .iter()
        .any(|m| m.albedo_tex.is_some() || m.mr_tex.is_some() || m.emissive_tex.is_some());
    if textured && !high.has_uvs() {
        return Err("textured source needs TEXCOORD_0".into());
    }
    if let Some(low) = target.as_mut() {
        match mode.as_str() {
            "normalized-low" => normalize(&mut high, None),
            "sculta" => {
                normalize(&mut high, Some(low));
                // Sculta splits hard edges. Restore adjacency before unwrapping.
                weld(low, 1e-7);
                low.uvs.clear();
            }
            _ => (),
        }
        if low.tris.is_empty() {
            return Err("empty target after welding".into());
        }
        // Only the target geometry/UVs are inputs. Never inherit its material.
        low.materials.clear();
        low.tri_mat.clear();
        low.colors.clear();
        low.albedo_tex = None;
        if !low.has_uvs() {
            atlas::unwrap(low)?;
        }
    } else {
        if textured {
            return Err("assembly expects untextured parts; use pair for textured meshes".into());
        }
        atlas::unwrap(&mut high)?;
    }
    let low = target.as_ref().unwrap_or(&high);
    let prepared = start.elapsed();
    let bake = bake_pbr_maps(low, &high, size, 16)?;
    if bake.resolution != size {
        return Err("unexpected bake resolution".into());
    }
    if bake.baked_texels == 0 {
        return Err("no UV texels baked".into());
    }
    let elapsed = start.elapsed();
    let mut asset = AssetState::new();
    asset.mesh = target.unwrap_or(high);
    asset.mesh.part_names.clear();
    asset.mesh.tri_part.clear();
    asset.bake_report = Some(bake.into());
    let bytes = export_glb(&asset, false);
    let mut f = fs::OpenOptions::new()
        .create_new(true)
        .write(true)
        .open(output)
        .map_err(|e| e.to_string())?;
    f.write_all(&bytes).map_err(|e| e.to_string())?;
    println!(
        "{{\"triangles\":{},\"prepare_s\":{},\"bake_s\":{},\"total_s\":{}}}",
        asset.mesh.tris.len(),
        prepared.as_secs_f64(),
        (elapsed - prepared).as_secs_f64(),
        start.elapsed().as_secs_f64()
    );
    Ok(())
}
fn main() {
    if let Err(msg) = run() {
        eprintln!("{msg}");
        std::process::exit(1);
    }
}
