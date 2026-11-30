# Car report — W 138.0 mm, x_front 55.4 mm, d_halo 23.1 mm

## Mass

| item | value |
|---|---|
| mass as manufactured (T3.6) | 46.62 g |
| mass by the model's rollup | 46.62 g |
| COM x / z | 157.5 / 23.4 mm |
| wheel design | team_stl (mean I 140.8 g·mm²) |

## Legality — 190 checks, 7 failed

| rule | margin | pass | note |
|---|---|---|---|
| P4.T6.1_fw_tether_corridor | -14.74 | **NO** | margin -14.735 |
| P4.fit_front_flush_with_the_underside | -0.01 | **NO** | margin -0.012 |
| P4.fit_rear_flush_with_the_underside | -0.08 | **NO** | margin -0.083 |
| T3.6_mass | -1.38 | **NO** | 46.62 g incl. 0.00 g ballast (as manufactured) |
| T6.1_tether_line_clear | -1.00 | **NO** | line at z 6.00 mm blocked by printed_front_assembly at x 20.8 mm (ahead of the front guide) |
| T7.12.1_rear_support_in_cylinder | -0.20 | **NO** | reaches 14.32 mm from the axle, wheel radius 14.12 mm |
| T7.13_rear_claw_clearance | -1.00 | **NO** | 21 of 552 claw points blocked; blocked by ['supports', 'supports piece bounds mm']; points mm {'supports': [[199.74, 14.8, 24.8], [197.73, 14.8, 25.73], [195.6, 14.8, 26.3], [193.4, 14.8, 26.5], [191.2, 14.8, 26.3], [189.07, 14.8, 25.73], [187.06, 14.8, 24.8], [199.74, 15.27, 24.8], [197.73, 15.27, 25.73], [195.6, 15.27, 26.3], [193.4, 15.27, 26.5], [191.2, 15.27, 26.3], [189.07, 15.27, 25.73], [187.06, 15.27, 24.8], [199.74, 15.73, 24.8], [197.73, 15.73, 25.73], [195.6, 15.73, 26.3], [193.4, 15.73, 26.5], [191.2, 15.73, 26.3], [189.07, 15.73, 25.73], [187.06, 15.73, 24.8]], 'supports piece bounds mm': [[[181.4, 0.0, 2.12], [205.4, 32.45, 28.06]]]} |
| P4.T3.4_rw_width | +7.96 | yes | margin +7.956 |
| P4.T3.7_front_hubcap_clearance | +0.62 | yes | margin +0.623 |
| P4.T3.7_front_support_clearance | +0.62 | yes | margin +0.623 |
| P4.T3.7_nose_clearance | +6.26 | yes | margin +6.258 |
| P4.T3.7_rear_hubcap_clearance | +0.62 | yes | margin +0.623 |
| P4.T3.7_rear_support_clearance | +0.62 | yes | margin +0.623 |
| P4.T3.7_tether_clearance | +0.50 | yes | margin +0.500 |
| P4.T6.1_front_guide | +5.00 | yes | margin +5.000 |
| P4.T6.1_rear_guide | +5.00 | yes | margin +5.000 |
| P4.T6.2_id_max | +1.50 | yes | margin +1.500 |
| P4.T6.2_id_min | +1.00 | yes | margin +1.000 |
| P4.T7.12.1_front_support_in_cylinder | +0.10 | yes | margin +0.102 |
| P4.T7.12.1_rear_support_in_cylinder | +0.10 | yes | margin +0.100 |
| P4.T7.13_front_support_clear_of_claw | +0.62 | yes | margin +0.623 |
| P4.T7.13_rear_support_clear_of_claw | +0.15 | yes | margin +0.150 |
| P4.T7.2_front_gap | +8.50 | yes | margin +8.500 |
| P4.T7.2_rear_gap | +2.50 | yes | margin +2.500 |
| P4.T7.4_front_contact | +0.25 | yes | margin +0.250 |
| P4.T7.4_rear_contact | +0.25 | yes | margin +0.250 |
| P4.T7.5_diameter_max | +3.75 | yes | margin +3.753 |
| P4.T7.5_diameter_min | +0.25 | yes | margin +0.247 |
| P4.T8.2_fw_inside_overhang | +15.74 | yes | margin +15.742 |
| P4.T8.2_nose_cone_overhang | +8.00 | yes | margin +8.003 |
| P4.T8.5.1_fw_support_ahead_of_ref_A | +5.90 | yes | margin +5.900 |
| P4.T8.5.1_fw_support_half_width | +6.70 | yes | margin +6.700 |
| P4.T8.5.1_fw_support_height | +7.26 | yes | margin +7.258 |
| P4.T8.5.1_nose_half_width | +5.50 | yes | margin +5.500 |
| P4.T8.5.1_nose_height | +0.20 | yes | margin +0.200 |
| P4.T8.5.2_fw_ahead_of_ref_A | +6.00 | yes | margin +6.000 |
| P4.T8.5.2_fw_height_outboard | +10.63 | yes | margin +10.631 |
| P4.T8.6.1_fw_segment | +3.20 | yes | margin +3.200 |
| P4.T8.6.2_fw_chord_max | +6.74 | yes | margin +6.742 |
| P4.T8.6.2_fw_chord_min | +3.26 | yes | margin +3.258 |
| P4.T8.6.3_fw_thickness_max | +3.26 | yes | margin +3.261 |
| P4.T8.6.3_fw_thickness_min | +0.74 | yes | margin +0.739 |
| P4.T8.7_fw_body | +2.41 | yes | margin +2.407 |
| P4.T8.7_fw_nose | +0.20 | yes | margin +0.198 |
| P4.T8.7_fw_track | +1.63 | yes | margin +1.631 |
| P4.T8.7_fw_wheel | +2.88 | yes | margin +2.877 |
| P4.T9.4.1_rw_behind_ref_B | +3.51 | yes | margin +3.511 |
| P4.T9.4.2_rw_overhang | +14.01 | yes | margin +14.007 |
| P4.T9.4.3_rw_height | +12.04 | yes | margin +12.044 |
| P4.T9.5.1_rw_span | +0.20 | yes | margin +0.200 |
| P4.T9.5.2_rw_chord_max | +9.70 | yes | margin +9.700 |
| P4.T9.5.2_rw_chord_min | +0.30 | yes | margin +0.300 |
| P4.T9.5.3_rw_thick_max | +3.70 | yes | margin +3.696 |
| P4.T9.5.3_rw_thick_min | +0.30 | yes | margin +0.304 |
| P4.T9.5.4_rw_height_deviation | +13.27 | yes | margin +13.266 |
| P4.T9.6_rw_clear_air | +0.38 | yes | margin +0.382 |
| P4.T9.7_rw_seen_from_front | +3.11 | yes | margin +3.115 |
| P4.fit_front_arm_reaches_disc | +15.17 | yes | margin +15.173 |
| P4.fit_front_clear_of_chamber_wall | +0.00 | yes | margin +0.000 |
| P4.fit_front_closed_solid | +0.00 | yes | margin +0.000 |
| P4.fit_front_disc_in_rim | +1.22 | yes | margin +1.220 |
| P4.fit_front_hubcap_in_rim | +1.22 | yes | margin +1.220 |
| P4.fit_front_one_piece | +0.00 | yes | margin +0.000 |
| P4.fit_rear_arm_reaches_disc | +8.91 | yes | margin +8.907 |
| P4.fit_rear_clear_of_chamber_wall | +0.00 | yes | margin +0.000 |
| P4.fit_rear_closed_solid | +0.00 | yes | margin +0.000 |
| P4.fit_rear_disc_in_rim | +1.22 | yes | margin +1.220 |
| P4.fit_rear_hubcap_in_rim | +1.22 | yes | margin +1.220 |
| P4.fit_rear_one_piece | +0.00 | yes | margin +0.000 |
| P4.fw_supported | +0.00 | yes | margin +0.000 |
| P4.load_front_arm_stress | +16.99 | yes | margin +16.989 |
| P4.load_front_bearing_sag | +0.07 | yes | margin +0.066 |
| P4.load_front_disc_stress | +13.85 | yes | margin +13.850 |
| P4.load_front_foam_bearing | +0.20 | yes | margin +0.205 |
| P4.load_front_saddle_stress | +13.93 | yes | margin +13.930 |
| P4.load_front_stub_stress | +12.20 | yes | margin +12.200 |
| P4.load_rear_arm_stress | +14.96 | yes | margin +14.958 |
| P4.load_rear_bearing_sag | +0.03 | yes | margin +0.032 |
| P4.load_rear_disc_stress | +14.10 | yes | margin +14.095 |
| P4.load_rear_foam_bearing | +0.01 | yes | margin +0.010 |
| P4.load_rear_saddle_stress | +16.44 | yes | margin +16.439 |
| P4.load_rear_stub_stress | +12.22 | yes | margin +12.222 |
| P4.machining_front_foam_over_slot | +0.15 | yes | margin +0.151 |
| P4.machining_front_slot_cut_from_below | +0.19 | yes | margin +0.194 |
| P4.machining_rear_foam_over_slot | +1.81 | yes | margin +1.806 |
| P4.machining_rear_slot_cut_from_below | +0.19 | yes | margin +0.193 |
| P4.nose_joint_abs_stress | +19.75 | yes | margin +19.751 |
| P4.nose_joint_foam_stress | +0.25 | yes | margin +0.251 |
| P4.nose_tenon_pocket_walls | +2.00 | yes | margin +2.000 |
| P4.rw_T7.9_zones | +1.00 | yes | margin +1.000 |
| P4.rw_support_T7.9_zones | +1.00 | yes | margin +1.000 |
| P4.rw_support_abs_stress | +17.28 | yes | margin +17.280 |
| P4.rw_support_wheel_clear | +23.39 | yes | margin +23.393 |
| P4.rw_supported | +1.00 | yes | margin +1.000 |
| P4.team_rw_no_centre_strut | +6.88 | yes | margin +6.882 |
| T3.3_only_listed_parts | +0.00 | yes | listed parts only |
| T3.4_width_max | +12.00 | yes | 73.0 mm |
| T3.4_width_min | +8.00 | yes | 73.0 mm |
| T3.5_height | +12.04 | yes | 53.0 mm |
| T3.7_clearance | +0.50 | yes | lowest non-wheel part: tethers at 2.00 mm |
| T4.1_single_body | +0.00 | yes | 1 bodies |
| T4.2_cargo_between_axles | +39.00 | yes | 39.0 mm behind the front axle, 39.0 mm ahead of the rear |
| T4.2_cargo_inside_body | +0.00 | yes | 0.3 mm3 missing |
| T4.4.1_halo_unchanged | +0.10 | yes | length, width, height [50.0, 25.0, 15.19] mm (y 0.00 to 12.50); official [50.0, 25.0, 15.19] mm (file y -12.50 to 0.00) |
| T4.4.2_halo_seen_from_front | +0.00 | yes | clear |
| T4.4.2_halo_seen_from_side | +0.00 | yes | clear |
| T4.4.3_halo_seen_from_top | +0.00 | yes | clear |
| T4.4.4_halo_fits_pocket | +0.00 | yes | 0.0 mm3 of one half of the halo in the foam |
| T4.4.4_pocket_floor | +0.16 | yes | within 0.338 mm of 24.0 mm; tops [24.34, 24.0, 24.0, 24.34, 24.12, 24.12, 24.12, 24.12] at x 70.5/110.5, pocket x 62.5-112.5 |
| T4.6_logo_decal_room | +0.00 | yes | 30 x 15 mm decal fits on the side |
| T4.7_team_number_room | +0.00 | yes | 8 mm number fits ahead of the halo |
| T5.1_diameter_max | +0.32 | yes | 18.5 plug: widest 18.180 mm fits; widest across 18.19 mm |
| T5.1_diameter_min | +0.18 | yes | 18.0 plug: the bore takes 18.180 mm all through |
| T5.2_height_max | +9.00 | yes | centre 31.00 mm above the track |
| T5.2_height_min | +1.00 | yes | centre 31.00 mm above the track |
| T5.3_depth_max | +7.37 | yes | 50.63 mm deep |
| T5.3_depth_min | +5.63 | yes | 50.63 mm deep |
| T5.4_angle | +2.95 | yes | +0.05 deg to the track |
| T5.5_chamber_clear | +0.00 | yes | nothing in the chamber |
| T5.5_wall | +0.00 | yes | 100.0% of the 3 mm annulus is solid |
| T5.6_cartridge_seen_all_round | +0.00 | yes | nothing round the cartridge |
| T5.6_protrusion | +8.87 | yes | shortest cartridge sticks out 13.87 mm |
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
| T7.12.1_front_support_in_cylinder | +0.18 | yes | reaches 13.94 mm from the axle, wheel radius 14.12 mm |
| T7.13_front_claw_clearance | +0.00 | yes | 0 of 552 claw points blocked |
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
| T8.2_nose_overhang | +8.07 | yes | 31.9 mm ahead of Ref A (nose) |
| T8.5.1_nose_half_width | +5.51 | yes | 9.49 mm out |
| T8.5.1_nose_z | +0.50 | yes | 24.50 mm high |
| T8.5.2_front_wing_ahead_of_ref_A | +6.00 | yes | reaches -6.00 mm past Ref A |
| T8.5.2_front_wing_height_outboard | +10.63 | yes | 9.37 mm high beyond 15 mm out |
| T8.6.1_front_span | +3.17 | yes | two segments of 28.17 mm (centre break to y 8.30) |
| T8.6.2_front_chord_max | +6.74 | yes | longest 18.26 mm |
| T8.6.2_front_chord_min | +3.26 | yes | shortest 18.26 mm |
| T8.6.2_front_vanes_overlap | +0.00 | yes | 1 element(s); one element |
| T8.6.3_front_thickness_max | +3.27 | yes | thickest 2.73 mm |
| T8.6.3_front_thickness_min | +0.73 | yes | thinnest 2.73 mm |
| T8.7_front_wing_clear_air_all_parts | +0.51 | yes | 5.51 mm to nose |
| T8.8_front_wing_seen_from_front | +0.00 | yes | 0.0 % of the wing outside the nose is hidden |
| T9.4.1_rear_wing_behind_ref_B | +3.51 | yes | starts +3.51 mm behind Ref B |
| T9.4.2_rear_overhang | +14.01 | yes | rear wing and support end 25.99 mm behind Ref B |
| T9.5.1_rear_span | +1.08 | yes | 51.08 mm unbroken (its own supports do not break it; other parts break it at y []) |
| T9.5.2_rear_chord_max | +9.70 | yes | longest 15.30 mm |
| T9.5.2_rear_chord_min | +0.30 | yes | shortest 15.30 mm |
| T9.5.2_rear_vanes_overlap | +0.00 | yes | 1 element(s); one element |
| T9.5.3_rear_thickness_max | +3.69 | yes | thickest 2.31 mm |
| T9.5.3_rear_thickness_min | +0.30 | yes | thinnest 2.30 mm |
| T9.5.4_rear_height_deviation | +13.26 | yes | top surface varies 1.74 mm |
| T9.6_rear_wing_clear_air_all_parts | +0.39 | yes | 5.39 mm to machined_body |
| T9.7_rear_wing_seen_from_front | +0.00 | yes | 0.0 % of the rear wing is hidden |
| attached_fwing | +0.28 | yes | closest 0.02 mm to the body |
| attached_halo | +0.29 | yes | closest 0.01 mm to the body |
| attached_nose | +0.30 | yes | closest 0.00 mm to the body |
| attached_rwing | +0.30 | yes | closest 0.00 mm to the body |
| attached_supports | +0.30 | yes | closest 0.00 mm to the body |
| attached_tethers | +0.30 | yes | closest 0.00 mm to the body |
| block_body_inside_official_block | +0.00 | yes | 0.0 mm3 outside the block |
| block_height | +6.20 | yes | 43.8 mm |
| block_length | +5.87 | yes | 217.1 mm |
| block_width | +4.17 | yes | 60.8 mm |
| nose_has_tenon | +4.00 | yes | tenon 8.00 mm into the foam, in a pocket from the bottom |
| nose_joint_bond_stress | +0.23 | yes | glued face at x 39.40 mm, 233 mm2: 0.234 MPa normal + 0.031 shear under 2 x (1.0, 0.5, 2.0) N at the wing (foam 0.5 MPa) |
| team_halo_face_joined | +0.01 | yes | 100.0 % of the halo's rear face has body behind it |
| team_halo_walled | +0.02 | yes | 0.0 % of the 3 mm wall round the halo's seat is air |
| team_rear_supports_at_tips | +0.00 | yes | every support joins the wing at its tips |

## Recommendations

- FIX LEGALITY FIRST: T7.12.1_rear_support_in_cylinder, T3.6_mass, T7.13_rear_claw_clearance, T6.1_tether_line_clear, P4.fit_front_flush_with_the_underside, P4.fit_rear_flush_with_the_underside, P4.T6.1_fw_tether_corridor.
