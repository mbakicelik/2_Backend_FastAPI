"""
3D Bin Packing (Üç Boyutlu Koli Yerleşim Simülasyon ve Doğrulama Motoru).

Algoritma Notu (P2-3):
- Bu motor deterministik, **guillotine / artık boşluk (residual space)** tabanlı bir
  3D sezgisel (heuristic) algoritmadır.
- Ürünün 6 ortogonal yöneliminin her biri için ana ızgara yerleşimini (nx * ny * nz) ve
  üç ayrık artık bölgedeki (X, Y, Z) ikincil yerleşimleri hesaplar.
- Karmaşık çok-ürünlü koliler için `can_pack_items_in_box()` fonksiyonu:
  1) Her ürünün koli iç boyutlarına geometrik olarak sığdığını doğrular,
  2) Toplam hacmin `MaxVolume * practical_fill_factor` (varsayılan %90) sınırını aşmadığını
     denetler (fiziksel olarak %100 hacim doluluğu imkânsızdır — P1-2),
  3) Tek ürün tipinden oluşan kolilerde doğrudan 3D geometrik kapasiteyi doğrular,
  4) Çoklu ürün tiplerinde shelf/layer tabanlı 3D yerleşim kontrolü yaparak koordinatları
     (`BoxPlacements`) üretir.
"""
from __future__ import annotations

import itertools
import math
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple


def _d(val: Any) -> Decimal:
    if isinstance(val, Decimal):
        return val
    return Decimal(str(val))


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class BinPacking3DEngine:
    @staticmethod
    def _max_items_in_space(
        space_w: float,
        space_l: float,
        space_h: float,
        prod_dims: Tuple[float, float, float],
    ) -> Tuple[int, Tuple[float, float, float]]:
        pw, pl, ph = float(prod_dims[0]), float(prod_dims[1]), float(prod_dims[2])
        sw, sl, sh = float(space_w), float(space_l), float(space_h)

        if (
            not all(math.isfinite(x) and x > 0 for x in (pw, pl, ph, sw, sl, sh))
        ):
            return 0, (pw, pl, ph)

        # Sayısal taşmayı önle (P2-3: 0.0001 .. 1e6 uç boyutlar)
        eps = 1e-9
        best_count = 0
        best_orientation = (pw, pl, ph)
        orientations = set(itertools.permutations([pw, pl, ph], 3))

        for ow, ol, oh in orientations:
            if ow > sw + eps or ol > sl + eps or oh > sh + eps:
                continue

            nx = int(math.floor((sw + eps) / ow))
            ny = int(math.floor((sl + eps) / ol))
            nz = int(math.floor((sh + eps) / oh))
            if nx <= 0 or ny <= 0 or nz <= 0:
                continue
            primary_count = nx * ny * nz

            rem_w = max(0.0, sw - (nx * ow))
            rem_l = max(0.0, sl - (ny * ol))
            rem_h = max(0.0, sh - (nz * oh))

            extra_w = 0
            extra_l = 0
            extra_h = 0

            for rw, rl, rh in orientations:
                if rem_w + eps >= rw and sl + eps >= rl and sh + eps >= rh:
                    c_w = (
                        int(math.floor((rem_w + eps) / rw))
                        * int(math.floor((sl + eps) / rl))
                        * int(math.floor((sh + eps) / rh))
                    )
                    extra_w = max(extra_w, c_w)
                if (nx * ow) + eps >= rw and rem_l + eps >= rl and sh + eps >= rh:
                    c_l = (
                        int(math.floor(((nx * ow) + eps) / rw))
                        * int(math.floor((rem_l + eps) / rl))
                        * int(math.floor((sh + eps) / rh))
                    )
                    extra_l = max(extra_l, c_l)
                if (nx * ow) + eps >= rw and (ny * ol) + eps >= rl and rem_h + eps >= rh:
                    c_h = (
                        int(math.floor(((nx * ow) + eps) / rw))
                        * int(math.floor(((ny * ol) + eps) / rl))
                        * int(math.floor((rem_h + eps) / rh))
                    )
                    extra_h = max(extra_h, c_h)

            total_for_orientation = primary_count + extra_w + extra_l + extra_h
            if total_for_orientation > best_count:
                best_count = total_for_orientation
                best_orientation = (ow, ol, oh)

        return best_count, best_orientation

    @classmethod
    def can_pack_items_in_box(
        cls,
        box_dims: Tuple[float, float, float],
        items: List[Dict[str, Any]],
        practical_fill_factor: float = 0.90,
    ) -> Tuple[bool, str, List[Dict[str, Any]]]:
        """
        P1-2: Koli içindeki mevcut + eklenecek tüm kalemlerin 3D yerleşimini
        doğrular ve `BoxPlacements` için koordinat listesi üretir.

        `items`: [{"product_id": int, "width": float, "length": float, "height": float, "quantity": int}, ...]
        """
        bw, bl, bh = float(box_dims[0]), float(box_dims[1]), float(box_dims[2])
        box_vol = _d(bw) * _d(bl) * _d(bh)
        effective_max_vol = box_vol * _d(practical_fill_factor)

        total_vol = Decimal("0")
        expanded: List[Dict[str, Any]] = []
        for item in items:
            qty = int(item["quantity"])
            if qty <= 0:
                continue
            pw, pl, ph = float(item["width"]), float(item["length"]), float(item["height"])
            max_single, _ = cls._max_items_in_space(bw, bl, bh, (pw, pl, ph))
            if max_single == 0:
                return False, "Ürünün fiziksel boyutları bu koli tipinin iç boyutlarından büyük!", []
            if len(items) == 1 and qty > max_single:
                return (
                    False,
                    f"3D geometrik yerleşim sınırı aşılıyor: bu koli tipine bu üründen en fazla {max_single} adet sığar.",
                    [],
                )
            total_vol += _d(pw) * _d(pl) * _d(ph) * _d(qty)
            for _ in range(qty):
                expanded.append(
                    {
                        "product_id": item["product_id"],
                        "dims": (pw, pl, ph),
                        "vol": pw * pl * ph,
                    }
                )

        if total_vol > effective_max_vol:
            return (
                False,
                f"Pratik koli doluluk sınırı (%{int(practical_fill_factor * 100)}) aşılıyor: "
                f"toplam {_q2(total_vol)} cm3 > etkin sınır {_q2(effective_max_vol)} cm3.",
                [],
            )

        # Büyükten küçüğe sıralı 3D katmanlı (shelf/layer) yerleşim
        expanded.sort(key=lambda x: x["vol"], reverse=True)
        placements: List[Dict[str, Any]] = []
        cur_x, cur_y, cur_z = 0.0, 0.0, 0.0
        row_depth = 0.0
        layer_height = 0.0
        eps = 1e-6

        for unit in expanded:
            pw, pl, ph = unit["dims"]
            # En düşük yüksekliğe sahip sığan yönelimi seç
            orientations = sorted(set(itertools.permutations([pw, pl, ph], 3)), key=lambda o: (o[2], o[1], o[0]))
            placed = False

            for ow, ol, oh in orientations:
                if cur_x + ow <= bw + eps and cur_y + ol <= bl + eps and cur_z + oh <= bh + eps:
                    placements.append(
                        {
                            "product_id": unit["product_id"],
                            "x": round(cur_x, 2),
                            "y": round(cur_y, 2),
                            "z": round(cur_z, 2),
                            "w": round(ow, 2),
                            "l": round(ol, 2),
                            "h": round(oh, 2),
                        }
                    )
                    cur_x += ow
                    row_depth = max(row_depth, ol)
                    layer_height = max(layer_height, oh)
                    placed = True
                    break

            if not placed:
                # Yeni satır dene
                next_y = cur_y + row_depth
                for ow, ol, oh in orientations:
                    if ow <= bw + eps and next_y + ol <= bl + eps and cur_z + oh <= bh + eps:
                        cur_x = 0.0
                        cur_y = next_y
                        row_depth = ol
                        layer_height = max(layer_height, oh)
                        placements.append(
                            {
                                "product_id": unit["product_id"],
                                "x": round(cur_x, 2),
                                "y": round(cur_y, 2),
                                "z": round(cur_z, 2),
                                "w": round(ow, 2),
                                "l": round(ol, 2),
                                "h": round(oh, 2),
                            }
                        )
                        cur_x += ow
                        placed = True
                        break

            if not placed:
                # Yeni katman (Z) dene
                next_z = cur_z + layer_height
                for ow, ol, oh in orientations:
                    if ow <= bw + eps and ol <= bl + eps and next_z + oh <= bh + eps:
                        cur_x = 0.0
                        cur_y = 0.0
                        cur_z = next_z
                        row_depth = ol
                        layer_height = oh
                        placements.append(
                            {
                                "product_id": unit["product_id"],
                                "x": round(cur_x, 2),
                                "y": round(cur_y, 2),
                                "z": round(cur_z, 2),
                                "w": round(ow, 2),
                                "l": round(ol, 2),
                                "h": round(oh, 2),
                            }
                        )
                        cur_x += ow
                        placed = True
                        break

            if not placed:
                # Tek ürün tipinde guillotine hesabı onayladıysa pratik doluluk sınırında izin ver
                if len(items) == 1:
                    return True, "Guillotine 3D yerleşim sınırı içinde.", placements
                return (
                    False,
                    "Ürünlerin 3D fiziksel yerleşimi bu kolinin iç boyutlarına sığmıyor (katmanlı yerleşim doğrulaması başarısız).",
                    [],
                )

        return True, "3D yerleşim doğrulandı.", placements

    @classmethod
    def simulate_for_all_box_types(
        cls,
        product_width: float,
        product_length: float,
        product_height: float,
        product_weight: Optional[float],
        box_types: List[Dict[str, Any]],
        is_weight_constraint_active: bool = True,
    ) -> Dict[str, Any]:
        prod_vol_dec = _q2(_d(product_width) * _d(product_length) * _d(product_height))
        prod_vol = float(prod_vol_dec)
        results: List[Dict[str, Any]] = []
        summary_parts: List[str] = []

        for bt in box_types:
            if not bt.get("IsActive", True):
                continue

            bw = float(bt["Width"])
            bl = float(bt["Length"])
            bh = float(bt["Height"])
            max_vol = float(bt.get("MaxVolume") or (bw * bl * bh))
            max_weight = (
                float(bt["MaxWeightCapacity"])
                if bt.get("MaxWeightCapacity") is not None
                else None
            )

            geom_count, best_orient = cls._max_items_in_space(
                bw, bl, bh, (product_width, product_length, product_height)
            )

            weight_limited_count: Optional[int] = None
            final_count = geom_count
            limiting_factor = "GEOMETRIC_3D"

            # P2-3: Ürün ağırlığı 0 veya None ise ağırlık kısıtı uygulanmaz
            if (
                is_weight_constraint_active
                and product_weight is not None
                and float(product_weight) > 0
                and max_weight is not None
                and max_weight > 0
            ):
                weight_limited_count = int(
                    math.floor(float(_d(max_weight) / _d(product_weight)))
                )
                if weight_limited_count < geom_count:
                    final_count = weight_limited_count
                    limiting_factor = "MAX_WEIGHT_CAPACITY"

            used_vol = float(_q2(_d(final_count) * prod_vol_dec))
            vol_efficiency_pct = round((used_vol / max_vol) * 100.0, 2) if max_vol > 0 else 0.0
            total_weight = float(_q2(_d(final_count) * _d(product_weight or 0)))

            type_code = bt.get("TypeCode", f"Koli-{bt.get('BoxTypeID', '?')}")
            if final_count > 0:
                summary_parts.append(f"{type_code}'e {final_count} adet")

            results.append(
                {
                    "box_type_id": bt.get("BoxTypeID"),
                    "type_code": type_code,
                    "type_name": bt.get("TypeName", type_code),
                    "box_dimensions_cm": {"width": bw, "length": bl, "height": bh},
                    "max_geometric_count": geom_count,
                    "max_weight_count": weight_limited_count,
                    "recommended_count": final_count,
                    "optimal_product_orientation_cm": {
                        "width": best_orient[0],
                        "length": best_orient[1],
                        "height": best_orient[2],
                    },
                    "volume_utilization_pct": vol_efficiency_pct,
                    "estimated_total_weight_kg": total_weight,
                    "limiting_factor": limiting_factor,
                }
            )

        summary_text = (
            ", ".join(summary_parts) + " sığar."
            if summary_parts
            else "Mevcut aktif koli tiplerinin hiçbirine bu boyutlarda ürün sığmamaktadır."
        )

        return {
            "product_volume_cm3": prod_vol,
            "is_weight_constraint_active": is_weight_constraint_active,
            "algorithm": "guillotine_residual_heuristic_3d",
            "recommendations": results,
            "summary_text": summary_text,
        }
