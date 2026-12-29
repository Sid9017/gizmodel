use hullyeah_core::{
    math::Vec2,
    mesh::Mesh,
    repair::{compact_unused_verts, weld},
    uv::unwrap_and_pack_uvs,
};

// Bound the cost of Hullyeah's rectangle packing on AI meshes with many seams.
// Recursively bisect along the longest axis so nearby triangles share a tile.
fn split(mesh: &Mesh, ids: &mut [usize], depth: usize) {
    if depth == 0 || ids.len() < 2 {
        return;
    }
    let center = |i: usize| {
        let [a, b, c] = mesh.tris[i];
        mesh.verts[a] + mesh.verts[b] + mesh.verts[c]
    };
    let mut min = center(ids[0]);
    let mut max = min;
    for &i in ids.iter() {
        let c = center(i);
        min = min.min(c);
        max = max.max(c);
    }
    let extent = max - min;
    let axis = (0..3)
        .max_by(|&i, &j| extent.get(i).total_cmp(&extent.get(j)))
        .unwrap();
    let mid = ids.len() / 2;
    ids.select_nth_unstable_by(mid, |&i, &j| {
        center(i).get(axis).total_cmp(&center(j).get(axis))
    });
    let (l, r) = ids.split_at_mut(mid);
    split(mesh, l, depth - 1);
    split(mesh, r, depth - 1);
}

fn groups(mesh: &Mesh, dim: usize) -> Vec<Vec<usize>> {
    let n = dim * dim;
    if !mesh.has_parts() {
        let mut ids: Vec<_> = (0..mesh.tris.len()).collect();
        split(mesh, &mut ids, n.ilog2() as usize);
        return (0..n)
            .map(|i| ids[i * ids.len() / n..(i + 1) * ids.len() / n].to_vec())
            .collect();
    }
    // Keep each solid part intact and distribute its surface area across tiles.
    let mut parts = vec![(0.0, Vec::new()); mesh.part_names.len()];
    for (i, &id) in mesh.tri_part.iter().enumerate() {
        let part = &mut parts[id as usize];
        part.0 += mesh.tri_area(mesh.tris[i]);
        part.1.push(i);
    }
    parts.sort_by(|a, b| b.0.total_cmp(&a.0));
    let mut groups = vec![Vec::new(); n];
    let mut area = vec![0.0; n];
    for (size, ids) in parts {
        let j = (0..n)
            .min_by(|&i, &j| f64::total_cmp(&area[i], &area[j]))
            .unwrap();
        groups[j].extend(ids);
        area[j] += size;
    }
    groups
}

pub fn unwrap(mesh: &mut Mesh) -> Result<(), String> {
    let dim = if mesh.used_part_count() > 100 {
        6
    } else if mesh.tris.len() > 1000 {
        4
    } else {
        1
    };
    let tiles = groups(mesh, dim);
    let mut uv = vec![[Vec2::ZERO; 3]; mesh.tris.len()];
    std::thread::scope(|scope| {
        let mut jobs = Vec::new();
        for (j, ids) in tiles.iter().enumerate() {
            if ids.is_empty() {
                continue;
            }
            let mut sub = Mesh::new(format!("tile{j}"));
            sub.verts = mesh.verts.clone();
            sub.part_names = mesh.part_names.clone();
            sub.materials = mesh.materials.clone();
            for &i in ids {
                sub.tris.push(mesh.tris[i]);
                if mesh.has_parts() {
                    sub.tri_part.push(mesh.tri_part[i]);
                }
                if mesh.has_materials() {
                    sub.tri_mat.push(mesh.tri_mat[i]);
                }
            }
            compact_unused_verts(&mut sub);
            jobs.push(scope.spawn(move || {
                // Weld only this copy for assemblies, preserving their hard edges.
                if sub.has_parts() {
                    weld(&mut sub, 1e-7);
                }
                let report = unwrap_and_pack_uvs(&mut sub, 45., 0.002 * dim as f64);
                (j, ids, report, sub)
            }));
        }
        for job in jobs {
            let (j, ids, report, sub) = job.join().map_err(|_| "UV worker failed")?;
            if report.overlapping_charts != 0 || !sub.has_uvs() || sub.tris.len() != ids.len() {
                return Err(format!("invalid UV tile {j}"));
            }
            for (local, &i) in ids.iter().enumerate() {
                for k in 0..3 {
                    if (mesh.verts[mesh.tris[i][k]] - sub.verts[sub.tris[local][k]]).len() > 1e-6 {
                        return Err("UV vertex order changed".to_string());
                    }
                    let v = sub.uvs[local][k];
                    uv[i][k] = Vec2::new(
                        (v.x + (j % dim) as f64) / dim as f64,
                        (v.y + (j / dim) as f64) / dim as f64,
                    );
                }
            }
        }
        Ok(())
    })?;
    mesh.uvs = uv;
    Ok(())
}
