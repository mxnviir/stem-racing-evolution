# Car report — W 138.0 mm, x_front 55.4 mm, d_halo 23.1 mm

## Mass

| item | value |
|---|---|
| mass as manufactured (T3.6) | 86.46 g |
| mass by the model's rollup | 86.46 g |
| COM x / z | 147.6 / 23.7 mm |
| wheel design | team_stl (mean I 140.8 g·mm²) |

## Legality — 185 checks, 5 failed

| rule | margin | pass | note |
|---|---|---|---|
| P4.nose_joint_foam_stress | -0.07 | **NO** | margin -0.074 |
| T3.7_clearance | -0.24 | **NO** | lowest non-wheel part: nose at 1.26 mm |
| T4.2_cargo_inside_body | -0.03 | **NO** | 26.8 mm3 missing; at 4.9 mm3 in [[94.4, -6.4, 14.0], [108.9, 6.4, 23.9]]; 0.0 mm3 in [[94.4, -27.5, 23.4], [95.0, -27.3, 23.9]]; 0.0 mm3 in [[94.7, 27.1, 23.9], [95.5, 27.4, 23.9]] |
| T9.6_rear_wing_clear_air_all_parts | -1.00 | **NO** | no point of the wing outside its supports' joints to measure |
| nose_joint_bond_stress | -0.44 | **NO** | glued face at x 39.40 mm, 31 mm2: 0.766 MPa normal + 0.173 shear under 2 x (1.0, 0.5, 2.0) N at the wing (foam 0.5 MPa) |
| P4.P4.T3.4_rw_width | +16.90 | yes | margin +16.900 |
| P4.P4.T8.2_fw_inside_overhang | +16.05 | yes | margin +16.053 |
| P4.P4.T8.5.2_fw_ahead_of_ref_A | +6.00 | yes | margin +6.000 |
| P4.P4.T8.5.2_fw_height_outboard | +10.65 | yes | margin +10.654 |
| P4.P4.T8.6.1_fw_segment | +0.60 | yes | margin +0.600 |
| P4.P4.T8.6.2_fw_chord_max | +7.05 | yes | margin +7.053 |
| P4.P4.T8.6.2_fw_chord_min | +2.95 | yes | margin +2.947 |
| P4.P4.T8.6.3_fw_thickness_max | +3.31 | yes | margin +3.308 |
| P4.P4.T8.6.3_fw_thickness_min | +0.69 | yes | margin +0.692 |
| P4.P4.T8.7_fw_body | +4.19 | yes | margin +4.187 |
| P4.P4.T8.7_fw_nose | +0.11 | yes | margin +0.112 |
| P4.P4.T8.7_fw_track | +1.65 | yes | margin +1.654 |
| P4.P4.T8.7_fw_wheel | +2.88 | yes | margin +2.877 |
| P4.P4.T9.4.1_rw_behind_ref_B | +1.11 | yes | margin +1.110 |
| P4.P4.T9.4.2_rw_overhang | +15.44 | yes | margin +15.439 |
| P4.P4.T9.4.3_rw_height | +1.89 | yes | margin +1.890 |
| P4.P4.T9.5.1_rw_span | +0.20 | yes | margin +0.200 |
| P4.P4.T9.5.2_rw_chord_max | +9.70 | yes | margin +9.700 |
| P4.P4.T9.5.2_rw_chord_min | +0.30 | yes | margin +0.300 |
| P4.P4.T9.5.3_rw_thick_max | +3.70 | yes | margin +3.696 |
| P4.P4.T9.5.3_rw_thick_min | +0.30 | yes | margin +0.304 |
| P4.P4.T9.5.4_rw_height_deviation | +3.22 | yes | margin +3.219 |
| P4.P4.T9.6_rw_clear_air | +0.44 | yes | margin +0.441 |
| P4.P4.T9.7_rw_seen_from_front | +5.40 | yes | margin +5.400 |
| P4.P4.field_chamber_keep | -0.00 | yes | margin -0.000 |
| P4.P4.field_front_support_joined | +0.00 | yes | margin +0.000 |
| P4.P4.field_front_support_stress | +20.00 | yes | margin +20.000 |
| P4.P4.field_support_joined | +0.00 | yes | margin +0.000 |
| P4.P4.field_support_stress | +19.75 | yes | margin +19.754 |
| P4.P4.fw_supported | +0.00 | yes | margin +0.000 |
| P4.P4.rw_T7.9_zones | +1.00 | yes | margin +1.000 |
| P4.P4.rw_supported | +1.00 | yes | margin +1.000 |
| P4.P4.team_rw_no_centre_strut | +8.56 | yes | margin +8.563 |
| P4.T3.7_front_hubcap_clearance | +0.32 | yes | margin +0.323 |
| P4.T3.7_front_support_clearance | +0.32 | yes | margin +0.323 |
| P4.T3.7_nose_clearance | +0.82 | yes | margin +0.820 |
| P4.T3.7_rear_hubcap_clearance | +0.32 | yes | margin +0.323 |
| P4.T3.7_rear_support_clearance | +0.32 | yes | margin +0.323 |
| P4.T3.7_tether_clearance | +0.50 | yes | margin +0.500 |
| P4.T6.1_front_guide | +5.00 | yes | margin +5.000 |
| P4.T6.1_rear_guide | +5.00 | yes | margin +5.000 |
| P4.T6.2_id_max | +1.50 | yes | margin +1.500 |
| P4.T6.2_id_min | +1.00 | yes | margin +1.000 |
| P4.T7.12.1_front_support_in_cylinder | +1.75 | yes | margin +1.753 |
| P4.T7.12.1_rear_support_in_cylinder | +2.06 | yes | margin +2.058 |
| P4.T7.13_front_support_clear_of_claw | +0.62 | yes | margin +0.623 |
| P4.T7.13_rear_support_clear_of_claw | +0.62 | yes | margin +0.623 |
| P4.T7.2_front_gap | +8.50 | yes | margin +8.500 |
| P4.T7.2_rear_gap | +2.50 | yes | margin +2.500 |
| P4.T7.4_front_contact | +0.25 | yes | margin +0.250 |
| P4.T7.4_rear_contact | +0.25 | yes | margin +0.250 |
| P4.T7.5_diameter_max | +3.75 | yes | margin +3.753 |
| P4.T7.5_diameter_min | +0.25 | yes | margin +0.247 |
| P4.T8.2_nose_cone_overhang | +0.60 | yes | margin +0.600 |
| P4.T8.5.1_nose_half_width | +0.20 | yes | margin +0.200 |
| P4.T8.5.1_nose_height | +0.20 | yes | margin +0.200 |
| P4.fit_front_arm_reaches_disc | +9.88 | yes | margin +9.881 |
| P4.fit_front_clear_of_chamber_wall | +0.00 | yes | margin +0.000 |
| P4.fit_front_closed_solid | +0.00 | yes | margin +0.000 |
| P4.fit_front_disc_in_rim | +1.22 | yes | margin +1.220 |
| P4.fit_front_flush_with_the_underside | +0.14 | yes | margin +0.145 |
| P4.fit_front_hubcap_in_rim | +1.22 | yes | margin +1.220 |
| P4.fit_front_one_piece | +0.00 | yes | margin +0.000 |
| P4.fit_rear_arm_reaches_disc | +2.97 | yes | margin +2.969 |
| P4.fit_rear_clear_of_chamber_wall | +0.00 | yes | margin +0.000 |
| P4.fit_rear_closed_solid | +0.00 | yes | margin +0.000 |
| P4.fit_rear_disc_in_rim | +1.22 | yes | margin +1.220 |
| P4.fit_rear_flush_with_the_underside | +0.13 | yes | margin +0.126 |
| P4.fit_rear_hubcap_in_rim | +1.22 | yes | margin +1.220 |
| P4.fit_rear_one_piece | +0.00 | yes | margin +0.000 |
| P4.load_front_arm_stress | +8.84 | yes | margin +8.842 |
| P4.load_front_bearing_sag | +0.01 | yes | margin +0.008 |
| P4.load_front_disc_stress | +12.83 | yes | margin +12.831 |
| P4.load_front_foam_bearing | +0.29 | yes | margin +0.286 |
| P4.load_front_saddle_stress | +8.06 | yes | margin +8.057 |
| P4.load_front_stub_stress | +12.20 | yes | margin +12.200 |
| P4.load_rear_arm_stress | +17.34 | yes | margin +17.343 |
| P4.load_rear_bearing_sag | +0.07 | yes | margin +0.067 |
| P4.load_rear_disc_stress | +13.45 | yes | margin +13.454 |
| P4.load_rear_foam_bearing | +0.33 | yes | margin +0.328 |
| P4.load_rear_saddle_stress | +12.23 | yes | margin +12.233 |
| P4.load_rear_stub_stress | +12.22 | yes | margin +12.222 |
| P4.machining_front_foam_over_slot | +0.00 | yes | margin +0.001 |
| P4.machining_front_slot_cut_from_below | +0.19 | yes | margin +0.188 |
| P4.machining_rear_foam_over_slot | +22.83 | yes | margin +22.831 |
| P4.machining_rear_slot_cut_from_below | +0.20 | yes | margin +0.199 |
| P4.nose_joint_abs_stress | +19.43 | yes | margin +19.426 |
| P4.nose_tenon_pocket_walls | +0.00 | yes | margin +0.000 |
| T3.3_only_listed_parts | +0.00 | yes | listed parts only |
| T3.4_width_max | +4.22 | yes | 80.8 mm |
| T3.4_width_min | +15.78 | yes | 80.8 mm |
| T3.5_height | +0.77 | yes | 64.2 mm |
| T3.6_mass | +38.46 | yes | 86.46 g incl. 0.00 g ballast (as manufactured) |
| T4.1_single_body | +0.00 | yes | 1 bodies |
| T4.2_cargo_between_axles | +39.00 | yes | 39.0 mm behind the front axle, 39.0 mm ahead of the rear |
| T4.4.1_halo_unchanged | +0.10 | yes | length, width, height [50.0, 25.0, 15.19] mm (y 0.00 to 12.50); official [50.0, 25.0, 15.19] mm (file y -12.50 to 0.00) |
| T4.4.2_halo_seen_from_front | +0.00 | yes | clear |
| T4.4.2_halo_seen_from_side | +0.00 | yes | clear |
| T4.4.3_halo_seen_from_top | +0.00 | yes | clear |
| T4.4.4_halo_fits_pocket | +0.00 | yes | 0.0 mm3 of one half of the halo in the foam |
| T4.4.4_pocket_floor | +0.24 | yes | within 0.262 mm of 24.0 mm; tops [24.26, 24.0, 24.0, 24.26, 24.12, 24.12, 24.12, 24.12] at x 70.5/110.5, pocket x 62.5-112.5 |
| T4.6_logo_decal_room | +0.00 | yes | 30 x 15 mm decal fits on the side |
| T4.7_team_number_room | +0.00 | yes | 8 mm number fits ahead of the halo |
| T5.1_diameter_max | +0.32 | yes | 18.5 plug: widest 18.179 mm fits; widest across 18.29 mm |
| T5.1_diameter_min | +0.17 | yes | 18.0 plug: the bore takes 18.174 mm all through |
| T5.2_height_max | +8.95 | yes | centre 31.05 mm above the track |
| T5.2_height_min | +1.05 | yes | centre 31.05 mm above the track |
| T5.3_depth_max | +8.38 | yes | 49.62 mm deep |
| T5.3_depth_min | +4.62 | yes | 49.62 mm deep |
| T5.4_angle | +2.96 | yes | +0.04 deg to the track |
| T5.5_chamber_clear | +0.00 | yes | nothing in the chamber |
| T5.5_wall | +0.00 | yes | 100.0% of the 3 mm annulus is solid |
| T5.6_cartridge_seen_all_round | +0.00 | yes | nothing round the cartridge |
| T5.6_protrusion | +9.88 | yes | shortest cartridge sticks out 14.88 mm |
| T6.1_front_guide_position | +5.00 | yes | +5.00 mm ahead of the front axle |
| T6.1_rear_guide_position | +5.00 | yes | +5.00 mm behind the rear axle |
| T6.1_two_guides | +0.00 | yes | 2 guide(s) |
| T6.2_front_hole_max | +1.51 | yes | 4.49 mm tool fits |
| T6.2_front_hole_min | +0.99 | yes | 4.49 mm tool fits |
| T6.2_rear_hole_max | +1.51 | yes | 4.49 mm tool fits |
| T6.2_rear_hole_min | +0.99 | yes | 4.49 mm tool fits |
| T7.10_wheelF_seen_from_side | +0.00 | yes | clear |
| T7.10_wheelR_seen_from_side | +0.00 | yes | clear |
| T7.11_front_wheel_seen_from_front | +0.00 | yes | clear |
| T7.12.1_front_support_in_cylinder | +1.75 | yes | reaches 12.37 mm from the axle, wheel radius 14.12 mm |
| T7.12.1_rear_support_in_cylinder | +2.06 | yes | reaches 12.07 mm from the axle, wheel radius 14.12 mm |
| T7.13_front_claw_clearance | +0.00 | yes | 0 of 552 claw points blocked |
| T7.13_rear_claw_clearance | +0.00 | yes | 0 of 552 claw points blocked |
| T7.1_four_wheels | +0.00 | yes | a front and a rear wheel each side |
| T7.2_front_gap | +8.50 | yes | 46.50 mm between the wheels |
| T7.2_rear_gap | +2.50 | yes | 32.50 mm between the wheels |
| T7.3_W_max | +2.00 | yes | 138.00 mm |
| T7.3_W_min | +18.00 | yes | 138.00 mm |
| T7.4_front_contact_width | +0.25 | yes | 13.25 mm at full diameter |
| T7.4_rear_contact_width | +0.25 | yes | 17.25 mm at full diameter |
| T7.5_front_diameter_max | +3.74 | yes | 28.26 mm |
| T7.5_front_diameter_min | +0.26 | yes | 28.26 mm |
| T7.5_rear_diameter_max | +3.74 | yes | 28.26 mm |
| T7.5_rear_diameter_min | +0.26 | yes | 28.26 mm |
| T7.6_front_on_track | +0.35 | yes | lowest point -0.30 mm |
| T7.6_rear_on_track | +0.35 | yes | lowest point -0.30 mm |
| T7.9.1_zone_clear | +0.00 | yes | nothing in the zone |
| T7.9.2_zone_clear | +0.00 | yes | nothing in the zone |
| T7.9.3_zone_clear | +0.00 | yes | nothing in the zone |
| T7.9.4_zone_clear | +0.00 | yes | nothing in the zone |
| T8.2_nose_overhang | +0.60 | yes | 39.4 mm ahead of Ref A (nose) |
| T8.5.1_nose_half_width | +0.25 | yes | 14.75 mm out |
| T8.5.1_nose_z | +0.50 | yes | 24.50 mm high |
| T8.5.2_front_wing_ahead_of_ref_A | +6.00 | yes | reaches -6.00 mm past Ref A |
| T8.5.2_front_wing_height_outboard | +10.66 | yes | 9.34 mm high beyond 15 mm out |
| T8.6.1_front_span | +0.77 | yes | two segments of 25.77 mm (centre break to y 14.58) |
| T8.6.2_front_chord_max | +7.05 | yes | longest 17.95 mm |
| T8.6.2_front_chord_min | +2.95 | yes | shortest 17.95 mm |
| T8.6.2_front_vanes_overlap | +0.00 | yes | 1 element(s); one element |
| T8.6.3_front_thickness_max | +3.31 | yes | thickest 2.69 mm |
| T8.6.3_front_thickness_min | +0.69 | yes | thinnest 2.69 mm |
| T8.7_front_wing_clear_air_all_parts | +0.24 | yes | 5.24 mm to nose |
| T8.8_front_wing_seen_from_front | +0.00 | yes | 0.0 % of the wing outside the nose is hidden |
| T9.4.1_rear_wing_behind_ref_B | +0.76 | yes | starts +0.76 mm behind Ref B |
| T9.4.2_rear_overhang | +0.25 | yes | rear wing and support end 39.75 mm behind Ref B |
| T9.5.1_rear_span | +1.11 | yes | 51.11 mm unbroken (its own supports do not break it; other parts break it at y []) |
| T9.5.2_rear_chord_max | +9.70 | yes | longest 15.30 mm |
| T9.5.2_rear_chord_min | +0.30 | yes | shortest 15.30 mm |
| T9.5.2_rear_vanes_overlap | +0.00 | yes | 1 element(s); one element |
| T9.5.3_rear_thickness_max | +3.69 | yes | thickest 2.31 mm |
| T9.5.3_rear_thickness_min | +0.30 | yes | thinnest 2.30 mm |
| T9.5.4_rear_height_deviation | +3.23 | yes | top surface varies 11.77 mm |
| T9.7_rear_wing_seen_from_front | +0.00 | yes | 0.0 % of the rear wing is hidden |
| attached_fwing | +0.30 | yes | closest 0.00 mm to the body |
| attached_halo | +0.29 | yes | closest 0.01 mm to the body |
| attached_nose | +0.30 | yes | closest 0.00 mm to the body |
| attached_rwing | +0.30 | yes | closest 0.00 mm to the body |
| attached_supports | +0.30 | yes | closest 0.00 mm to the body |
| attached_tethers | +0.30 | yes | closest 0.00 mm to the body |
| block_body_inside_official_block | +0.00 | yes | 0.0 mm3 outside the block |
| block_height | +8.38 | yes | 41.6 mm |
| block_length | +5.70 | yes | 217.3 mm |
| block_width | +3.58 | yes | 61.4 mm |
| nose_has_tenon | +4.00 | yes | tenon 8.00 mm into the foam, in a pocket from the bottom |
| team_halo_face_joined | +0.01 | yes | 100.0 % of the halo's rear face has body behind it |

## Recommendations

- FIX LEGALITY FIRST: T3.7_clearance, nose_joint_bond_stress, T4.2_cargo_inside_body, T9.6_rear_wing_clear_air_all_parts, P4.nose_joint_foam_stress.
