from collections import defaultdict
from itertools import product

import numpy as np
import scipy as sp
import scipy.optimize

from .log import logger
from .utils import bound_values


class Scaler:
    """
    Scale topology using given nodes and edges building blocks information.
    """

    def __init__(self, length_weight=1.0):
        """
        Inputs:
            topology: topology
            bbs: list of BuildingBlocks. The order of bb have to be same as
                topology.
            permutations
        """
        self.length_weight = length_weight

    def _connection_vector(self, topology, node_index, bb, perm, local_index):
        """Return the fitted building-block connection direction.

        Historical single-metal scaling treats M nodes the same as rigid
        N/cluster nodes at this stage: after Locator/Kabsch + permutation, the
        located building-block connection geometry defines the angular target.
        The current/final scaler machinery is otherwise unchanged.
        """
        vec = np.asarray(
            bb.connection_points[perm][local_index] - bb.centroid,
            dtype=float,
        )
        norm = np.linalg.norm(vec)
        if norm <= 1e-12:
            raise ValueError(
                f"Zero building-block connection direction for {bb.name}"
            )
        return vec / norm

    def scale(self, topology, bbs, perms, return_result=False):
        """
        Scale topology using building block information.
        Both lengths and angles are optimized during the process.
        """
        logger.debug("Scaler.scale starts.")

        # Get pairs of bond indices and images (periodic boundary) and
        pairs = []
        images = []
        c = topology.atoms.cell
        invc = np.linalg.inv(c)
        for e in topology.edge_indices:
            # ni: neigbor with index i.
            ni, nj = topology.neighbor_list[e]

            i = ni.index
            j = nj.index

            # Save index pair.
            pairs.append([i, j])

            # Calculate image.
            # d = d_{ij}
            d = nj.distance_vector - ni.distance_vector

            ri = topology.atoms.positions[i]
            rj = topology.atoms.positions[j]
            s = (d - (rj - ri)) @ invc

            images.append(s)

        # Type casting to np.array.
        pairs = np.array(pairs)
        images = np.around(images)

        # Calculate target norms and vectors for angles.
        # ij_vectors: list of vectors node i to j with building block size.
        ij_vectors = []
        ji_vectors = []
        for e in topology.edge_indices:
            # ni: neigbor with index i.
            ni, nj = topology.neighbor_list[e]

            i = ni.index
            j = nj.index

            # Find connection point index.
            for ci, n in enumerate(topology.neighbor_list[i]):
                zero_sum = np.abs(n.distance_vector + ni.distance_vector)
                if (zero_sum < 1e-3).all():
                    # ci saved.
                    break

            for cj, n in enumerate(topology.neighbor_list[j]):
                zero_sum = np.abs(n.distance_vector + nj.distance_vector)
                if (zero_sum < 1e-3).all():
                    # cj saved.
                    break

            # Get node bb length to the connection point.
            # cp: connection point.
            bb = bbs[i]
            p = perms[i]
            len_i = bb.lengths[p][ci]
            vec_i = self._connection_vector(topology, i, bb, p, ci)

            bb = bbs[j]
            p = perms[j]
            len_j = bb.lengths[p][cj]
            vec_j = self._connection_vector(topology, j, bb, p, cj)

            edge_length = len_i + len_j
            if bbs[e] is not None:
                edge_length += 2 * bbs[e].lengths[0]

            # Rescaling.
            vec_i = vec_i / np.linalg.norm(vec_i) * edge_length
            vec_j = vec_j / np.linalg.norm(vec_j) * edge_length

            ij_vectors.append(vec_i)
            ji_vectors.append(vec_j)

        # Cast to numpy array.
        ij_vectors = np.array(ij_vectors)
        ji_vectors = np.array(ji_vectors)

        # Get angle triples.
        # Triples are used for tensor operations during optimization.

        # New data view of pairs and images for estimation of triples.
        data_view = defaultdict(list)
        for (i, j), image in zip(pairs, images):
            data_view[i].append((j, image))
            data_view[j].append((i, -image))

        # Triples for the calculatation of dots between r_{ij} and r_{ik}.
        ij = []
        ik = []

        ij_image = []
        ik_image = []

        # Weights for objective function.
        weights = []

        for i in topology.node_indices:
            neigbors = data_view[i]
            for (j, j_image), (k, k_image) in product(neigbors, repeat=2):
                ij.append([i, j])
                ik.append([i, k])

                ij_image.append(j_image)
                ik_image.append(k_image)

                if (j == k) and np.allclose(j_image, k_image):
                    # 2 for count collection for dot product of same edges.
                    weights.append(2 * self.length_weight)
                else:
                    weights.append(1.0)

        # Type cast.
        ij = np.array(ij)
        ik = np.array(ik)

        ij_image = np.array(ij_image)
        ik_image = np.array(ik_image)

        weights = np.array(weights)

        # Calculate target angles.
        # Similar method to above loops.
        vectors_view = defaultdict(list)
        for (i, j), v_ij, v_ji in zip(pairs, ij_vectors, ji_vectors):
            vectors_view[i].append(v_ij)
            vectors_view[j].append(v_ji)

        # Now, i represents node i (center). j and k are represent indices of
        # connection points from i.
        target_dots = []
        target_ij_vec = []
        target_ik_vec = []
        for i in topology.node_indices:
            # Get all connection point vectors of node i.
            vectors = vectors_view[i]
            # Product includes self dot product (vj == vk).
            for vj, vk in product(vectors, repeat=2):
                target_ij_vec.append(vj)
                target_ik_vec.append(vk)

        target_ij_vec = np.array(target_ij_vec)
        target_ik_vec = np.array(target_ik_vec)

        target_dots = np.sum(target_ij_vec * target_ik_vec, axis=-1)

        # Get max / min ratio of edge length.
        lengths = np.sqrt(target_dots[weights > 1.1])
        # for l in lengths:
        #    logger.info("Length: %.3f", l)
        max_len = np.max(lengths)
        min_len = np.min(lengths)
        ratio = max_len / min_len
        logger.debug("Max min ratio of edge length: %.3f", ratio)

        # Normalize target dots. This enhances the optimization convegences.
        max_dot = np.mean(np.abs(target_dots))
        target_dots /= max_dot

        # Helper functions for calculation of objective function.
        #
        # The objective and its gradient are one function, differentiated
        # by hand.  Upstream had ``jax.jit(jax.grad(fun))`` supply the
        # jacobian, which cost 554 MB of jax and jaxlib for this single
        # derivative; scipy was already doing the optimising.  See
        # PROVENANCE.md.
        #
        # Writing ``i``, ``j``, ``k`` for the three slots of a triple and
        # ``w`` for its weight, the objective is
        #
        #     L = mean_a  w_a (d_a - t_a)^2,
        #     d_a = u_a . v_a,
        #     u_a = (s_j - s_i + n_ij) C,   v_a = (s_k - s_i + n_ik) C
        #
        # over the fractional offsets f_a = s_j - s_i + n_ij and
        # h_a = s_k - s_i + n_ik.  With g_a = dL/dd_a the two derivatives
        # are
        #
        #     dL/dC = sum_a g_a (f_a (x) v_a + h_a (x) u_a)
        #     dL/df_a = g_a C v_a,   dL/dh_a = g_a C u_a
        #
        # and the second is scattered onto s by the chain rule, each
        # triple contributing +/- to s_j, s_k and twice to s_i.
        n_triples = len(ij)

        def value_and_gradient(x):
            """Objective and its gradient, for ``scipy``'s ``jac=True``.

            Returns
            -------
            tuple of (float, numpy.ndarray)
                The weighted mean-squared dot-product error, and its
                derivative with respect to the flat parameter vector
                (scaled positions followed by the nine cell entries).
            """
            n = topology.n_slots

            s = x[:-9].reshape(n, 3)
            c = x[-9:].reshape(3, 3)

            # Fractional offsets of each triple's two edge vectors.
            f = s[ij[:, 1]] - s[ij[:, 0]] + ij_image
            h = s[ik[:, 1]] - s[ik[:, 0]] + ik_image

            u = f @ c
            v = h @ c

            dots = np.sum(u * v, axis=-1)

            residual = dots - target_dots
            value = np.mean(np.square(residual) * weights)

            # dL/d(dots).
            g = (2.0 / n_triples) * weights * residual

            gc = f.T @ (g[:, None] * v) + h.T @ (g[:, None] * u)

            # dL/df and dL/dh, then scattered onto the positions.
            gf = (g[:, None] * v) @ c.T
            gh = (g[:, None] * u) @ c.T

            gs = np.zeros((n, 3))
            np.add.at(gs, ij[:, 1], gf)
            np.add.at(gs, ij[:, 0], -gf)
            np.add.at(gs, ik[:, 1], gh)
            np.add.at(gs, ik[:, 0], -gh)

            gradient = np.concatenate([gs.reshape(-1), gc.reshape(-1)])

            return float(value), gradient

        # Prepare geometry optimization.
        # Make initial value.
        # cell[:] cast ase.Cell to numpy array.
        c = topology.atoms.cell[:]
        s = topology.atoms.get_scaled_positions()
        x0 = np.concatenate([s.reshape(-1), c.reshape(-1)])

        # Bounds.
        zeros = np.zeros(shape=s.size)
        ones = np.ones(shape=s.size)

        # Constaints for scaled positions.
        bounds = np.stack([zeros, ones], axis=1).tolist()
        # No constraints on cell matrix values.
        for i in range(9):
            bounds.append([None, None])

        logger.info("Topology optimization starts.")
        # Perform optimization.
        result = sp.optimize.minimize(
            x0=x0,
            fun=value_and_gradient,
            jac=True,
            method="L-BFGS-B",
            bounds=bounds,
            options={"maxiter": 1000},
        )

        n = topology.n_slots
        # Get output x.
        x = result.x
        c = x[-9:].reshape(3, 3)
        s = x[:-9].reshape(n, 3)

        logger.info("MESSAGE: %s", result.message)
        logger.info("SUCCESS: %s", result.success)
        logger.info("ITER: %s", result.nit)
        logger.info("OBJ: %.3f", result.fun)

        # Update neigbors list in topology.
        new_data = [[] for _ in range(topology.n_slots)]
        # Rescaling cell to original scale.
        c *= np.sqrt(max_dot)
        # Transform to Cartesian coordinates.
        r = s @ c
        invc = np.linalg.inv(c)
        inv_old_c = np.linalg.inv(topology.atoms.cell)
        for e in topology.edge_indices:
            ni, nj = topology.neighbor_list[e]

            i = ni.index
            j = nj.index

            ri = topology.atoms.positions[i]
            rj = topology.atoms.positions[j]

            d = nj.distance_vector - ni.distance_vector

            image = (d - (rj - ri)) @ inv_old_c

            # Calculate new edge center.
            ri = r[i]
            rj = r[j]

            d = rj - ri + np.dot(image, c)

            # Select center position wrapped by unit cell.
            rc = ri + 0.5 * d
            sc = np.dot(rc, invc)
            # Boundary wrap
            sc = bound_values(sc)
            if (sc < 0).any() or (sc > 1).any():
                rc = np.around(rj - 0.5 * d, decimals=3)
            r[e] = rc

            # Save in proper order.
            new_data[e] += [(i, -0.5 * d), (j, 0.5 * d)]

        # Should change this stupidly nested loop.
        # The new neigbor list is updated with same order of original neigbor
        # list. Then we can use the permutation information for new location
        # after topology scaling.
        for i in topology.node_indices:
            # Same order loop. Note that topology is the original.
            for n in topology.neighbor_list[i]:
                e = n.index
                d = n.distance_vector
                # Find cross reference.
                for j, en in enumerate(topology.neighbor_list[e]):
                    if np.linalg.norm(d + en.distance_vector) < 1e-4:
                        # j and en saved.
                        break

                _, v = new_data[e][j]
                new_data[i].append((e, -v))

        # Make scaled topology.
        s = np.dot(r, invc)
        s = bound_values(s)
        r = np.dot(s, c)

        scaled_topology = topology.copy()
        scaled_topology.atoms.set_positions(r)
        scaled_topology.atoms.set_cell(c)
        scaled_topology.neighbor_list.set_data(new_data)

        if return_result:
            return scaled_topology, result
        else:
            return scaled_topology
