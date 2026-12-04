# Car report — W 138.0 mm, x_front 55.4 mm, d_halo 23.1 mm

## Mass

| item | value |
|---|---|
| mass as manufactured (T3.6) | 48.42 g |
| mass by the model's rollup | 48.42 g |
| COM x / z | 155.5 / 23.6 mm |
| wheel design | team_stl (mean I 140.8 g·mm²) |

## Legality — 184 checks, 12 failed

| rule | margin | pass | note |
|---|---|---|---|
| P4.fit_front_one_piece | -1032.99 | **NO** | margin -1032.990 |
| P4.load_front_arm_stress | -inf | **NO** | margin -inf |
| P4.load_front_bearing_sag | -inf | **NO** | margin -inf |
| P4.load_front_saddle_stress | -inf | **NO** | margin -inf |
| P4.machining_front_foam_over_slot | -2.99 | **NO** | margin -2.991 |
| P4.nose_joint_foam_stress | -0.03 | **NO** | margin -0.027 |
| P4.rw_supported | -1.00 | **NO** | margin -1.000 |
| T7.12.1_front_support_in_cylinder | -0.20 | **NO** | reaches 14.32 mm from the axle, wheel radius 14.12 mm |
| T7.12.1_rear_support_in_cylinder | -0.20 | **NO** | reaches 14.32 mm from the axle, wheel radius 14.12 mm |
| T7.13_rear_claw_clearance | -1.00 | **NO** | 11 of 552 claw points blocked; blocked by ['supports', 'supports piece bounds mm']; points mm {'supports': [[199.74, 14.8, 24.8], [197.73, 14.8, 25.73], [195.6, 14.8, 26.3], [193.4, 14.8, 26.5], [191.2, 14.8, 26.3], [189.07, 14.8, 25.73], [197.73, 15.27, 25.73], [195.6, 15.27, 26.3], [193.4, 15.27, 26.5], [191.2, 15.27, 26.3], [189.07, 15.27, 25.73]], 'supports piece bounds mm': [[[181.4, 0.0, 2.12], [205.4, 32.45, 28.09]]]} |
| attached_rwing | -5.12 | **NO** | closest 5.42 mm to the body |
| nose_joint_bond_stress | -0.09 | **NO** | glued face at x 39.40 mm, 173 mm2: 0.543 MPa normal + 0.050 shear under 2 x (1.0, 0.5, 2.0) N at the wing (foam 0.5 MPa) |
| P4.T3.4_rw_width | +16.90 | yes | margin +16.900 |
| P4.T3.7_front_hubcap_clearance | +0.62 | yes | margin +0.623 |
| P4.T3.7_front_support_clearance | +1.73 | yes | margin +1.733 |
| P4.T3.7_nose_clearance | +7.44 | yes | margin +7.445 |
| P4.T3.7_rear_hubcap_clearance | +0.62 | yes | margin +0.623 |
| P4.T3.7_rear_support_clearance | +0.62 | yes | margin +0.623 |
| P4.T3.7_tether_clearance | +0.50 | yes | margin +0.500 |
| P4.T6.1_front_guide | +5.00 | yes | margin +5.000 |
| P4.T6.1_fw_tether_corridor | +1.00 | yes | margin +1.000 |
| P4.T6.1_rear_guide | +5.00 | yes | margin +5.000 |
| P4.T6.2_id_max | +1.50 | yes | margin +1.500 |
| P4.T6.2_id_min | +1.00 | yes | margin +1.000 |
| P4.T7.12.1_front_support_in_cylinder | +0.10 | yes | margin +0.100 |
| P4.T7.12.1_rear_support_in_cylinder | +0.10 | yes | margin +0.100 |
| P4.T7.13_front_support_clear_of_claw | +12.62 | yes | margin +12.623 |
| P4.T7.13_rear_support_clear_of_claw | +0.15 | yes | margin +0.150 |
| P4.T7.2_front_gap | +8.50 | yes | margin +8.500 |
| P4.T7.2_rear_gap | +2.50 | yes | margin +2.500 |
| P4.T7.4_front_contact | +0.25 | yes | margin +0.250 |
| P4.T7.4_rear_contact | +0.25 | yes | margin +0.250 |
| P4.T7.5_diameter_max | +3.75 | yes | margin +3.753 |
| P4.T7.5_diameter_min | +0.25 | yes | margin +0.247 |
| P4.T8.2_fw_inside_overhang | +11.71 | yes | margin +11.709 |
| P4.T8.2_nose_cone_overhang | +6.30 | yes | margin +6.296 |
| P4.T8.5.1_fw_support_ahead_of_ref_A | +5.90 | yes | margin +5.900 |
| P4.T8.5.1_fw_support_half_width | +5.42 | yes | margin +5.424 |
| P4.T8.5.1_fw_support_height | +8.85 | yes | margin +8.855 |
| P4.T8.5.1_nose_half_width | +1.28 | yes | margin +1.279 |
| P4.T8.5.1_nose_height | +0.20 | yes | margin +0.200 |
| P4.T8.5.2_fw_ahead_of_ref_A | +6.00 | yes | margin +6.000 |
| P4.T8.5.2_fw_height_outboard | +10.33 | yes | margin +10.329 |
| P4.T8.6.1_fw_segment | +1.92 | yes | margin +1.924 |
| P4.T8.6.2_fw_chord_max | +2.71 | yes | margin +2.709 |
| P4.T8.6.2_fw_chord_min | +7.29 | yes | margin +7.291 |
| P4.T8.6.3_fw_thickness_max | +2.66 | yes | margin +2.656 |
| P4.T8.6.3_fw_thickness_min | +1.34 | yes | margin +1.344 |
| P4.T8.7_fw_body | +3.56 | yes | margin +3.558 |
| P4.T8.7_fw_nose | +0.19 | yes | margin +0.185 |
| P4.T8.7_fw_track | +1.33 | yes | margin +1.329 |
| P4.T8.7_fw_wheel | +2.88 | yes | margin +2.877 |
| P4.T9.4.1_rw_behind_ref_B | +4.08 | yes | margin +4.080 |
| P4.T9.4.2_rw_overhang | +13.66 | yes | margin +13.660 |
| P4.T9.4.3_rw_height | +6.13 | yes | margin +6.135 |
| P4.T9.5.1_rw_span | +0.20 | yes | margin +0.200 |
| P4.T9.5.2_rw_chord_max | +9.70 | yes | margin +9.700 |
| P4.T9.5.2_rw_chord_min | +0.30 | yes | margin +0.300 |
| P4.T9.5.3_rw_thick_max | +3.70 | yes | margin +3.696 |
| P4.T9.5.3_rw_thick_min | +0.30 | yes | margin +0.304 |
| P4.T9.5.4_rw_height_deviation | +9.10 | yes | margin +9.102 |
| P4.T9.6_rw_clear_air | +0.42 | yes | margin +0.424 |
| P4.T9.7_rw_seen_from_front | +4.38 | yes | margin +4.383 |
| P4.fit_front_arm_reaches_disc | +2.79 | yes | margin +2.791 |
| P4.fit_front_clear_of_chamber_wall | +0.00 | yes | margin +0.000 |
| P4.fit_front_closed_solid | +0.00 | yes | margin +0.000 |
| P4.fit_front_disc_in_rim | +1.22 | yes | margin +1.220 |
| P4.fit_front_flush_with_the_underside | +0.15 | yes | margin +0.150 |
| P4.fit_front_hubcap_in_rim | +1.22 | yes | margin +1.220 |
| P4.fit_rear_arm_reaches_disc | +3.46 | yes | margin +3.459 |
| P4.fit_rear_clear_of_chamber_wall | +0.00 | yes | margin +0.000 |
| P4.fit_rear_closed_solid | +0.00 | yes | margin +0.000 |
| P4.fit_rear_disc_in_rim | +1.22 | yes | margin +1.220 |
| P4.fit_rear_flush_with_the_underside | +0.12 | yes | margin +0.124 |
| P4.fit_rear_hubcap_in_rim | +1.22 | yes | margin +1.220 |
| P4.fit_rear_one_piece | +0.00 | yes | margin +0.000 |
| P4.fw_supported | +0.00 | yes | margin +0.000 |
| P4.load_front_disc_stress | +16.93 | yes | margin +16.928 |
| P4.load_front_foam_bearing | +0.44 | yes | margin +0.437 |
| P4.load_front_stub_stress | +12.20 | yes | margin +12.200 |
| P4.load_rear_arm_stress | +4.67 | yes | margin +4.665 |
| P4.load_rear_bearing_sag | +0.03 | yes | margin +0.026 |
| P4.load_rear_disc_stress | +16.95 | yes | margin +16.955 |
| P4.load_rear_foam_bearing | +0.41 | yes | margin +0.409 |
| P4.load_rear_saddle_stress | +15.63 | yes | margin +15.632 |
| P4.load_rear_stub_stress | +12.22 | yes | margin +12.222 |
| P4.machining_front_slot_cut_from_below | +0.20 | yes | margin +0.200 |
| P4.machining_rear_foam_over_slot | +1.77 | yes | margin +1.773 |
| P4.machining_rear_slot_cut_from_below | +0.20 | yes | margin +0.200 |
| P4.nose_joint_abs_stress | +19.47 | yes | margin +19.473 |
| P4.rw_T7.9_zones | +1.00 | yes | margin +1.000 |
| T3.3_only_listed_parts | +0.00 | yes | listed parts only |
| T3.4_width_max | +12.00 | yes | 73.0 mm |
| T3.4_width_min | +8.00 | yes | 73.0 mm |
| T3.5_height | +6.14 | yes | 58.9 mm |
| T3.6_mass | +0.42 | yes | 48.42 g incl. 0.00 g ballast (as manufactured) |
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
| T5.3_depth_max | +7.36 | yes | 50.64 mm deep |
| T5.3_depth_min | +5.64 | yes | 50.64 mm deep |
| T5.4_angle | +2.95 | yes | +0.05 deg to the track |
| T5.5_chamber_clear | +0.00 | yes | nothing in the chamber |
| T5.5_wall | +0.00 | yes | 100.0% of the 3 mm annulus is solid |
| T5.6_cartridge_seen_all_round | +0.00 | yes | nothing round the cartridge |
| T5.6_protrusion | +8.86 | yes | shortest cartridge sticks out 13.86 mm |
| T6.1_front_guide_position | +5.00 | yes | +5.00 mm ahead of the front axle |
| T6.1_rear_guide_position | +5.00 | yes | +5.00 mm behind the rear axle |
| T6.1_tether_line_clear | +0.00 | yes | line at z 6.00 mm clear from nose to tail |
| T6.1_two_guides | +0.00 | yes | 2 guide(s) |
| T6.2_front_hole_max | +1.51 | yes | 4.49 mm tool fits |
| T6.2_front_hole_min | +0.99 | yes | 4.49 mm tool fits |
| T6.2_rear_hole_max | +1.51 | yes | 4.49 mm tool fits |
| T6.2_rear_hole_min | +0.99 | yes | 4.49 mm tool fits |
| T7.10_wheelF_seen_from_side | +0.00 | yes | clear |
| T7.10_wheelR_seen_from_side | +0.00 | yes | clear |
| T7.11_front_wheel_seen_from_front | +0.00 | yes | clear |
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
| T8.2_nose_overhang | +6.35 | yes | 33.6 mm ahead of Ref A (nose) |
| T8.5.1_nose_half_width | +1.27 | yes | 13.73 mm out |
| T8.5.1_nose_z | +0.50 | yes | 24.50 mm high |
| T8.5.2_front_wing_ahead_of_ref_A | +6.00 | yes | reaches -6.00 mm past Ref A |
| T8.5.2_front_wing_height_outboard | +10.33 | yes | 9.67 mm high beyond 15 mm out |
| T8.6.1_front_span | +1.89 | yes | two segments of 26.89 mm (centre break to y 9.58) |
| T8.6.2_front_chord_max | +2.71 | yes | longest 22.29 mm |
| T8.6.2_front_chord_min | +7.29 | yes | shortest 22.29 mm |
| T8.6.2_front_vanes_overlap | +0.00 | yes | 1 element(s); one element |
| T8.6.3_front_thickness_max | +2.66 | yes | thickest 3.34 mm |
| T8.6.3_front_thickness_min | +1.34 | yes | thinnest 3.34 mm |
| T8.7_front_wing_clear_air_all_parts | +0.49 | yes | 5.49 mm to nose |
| T8.8_front_wing_seen_from_front | +0.00 | yes | 0.0 % of the wing outside the nose is hidden |
| T9.4.1_rear_wing_behind_ref_B | +4.08 | yes | starts +4.08 mm behind Ref B |
| T9.4.2_rear_overhang | +13.66 | yes | rear wing and support end 26.34 mm behind Ref B |
| T9.5.1_rear_span | +1.00 | yes | 51.00 mm unbroken (its own supports do not break it; other parts break it at y []) |
| T9.5.2_rear_chord_max | +9.70 | yes | longest 15.30 mm |
| T9.5.2_rear_chord_min | +0.30 | yes | shortest 15.30 mm |
| T9.5.2_rear_vanes_overlap | +0.00 | yes | 1 element(s); one element |
| T9.5.3_rear_thickness_max | +3.69 | yes | thickest 2.31 mm |
| T9.5.3_rear_thickness_min | +0.30 | yes | thinnest 2.30 mm |
| T9.5.4_rear_height_deviation | +9.11 | yes | top surface varies 5.89 mm |
| T9.6_rear_wing_clear_air_all_parts | +0.42 | yes | 5.42 mm to machined_body |
| T9.7_rear_wing_seen_from_front | +0.00 | yes | 0.0 % of the rear wing is hidden |
| attached_fwing | +0.29 | yes | closest 0.01 mm to the body |
| attached_halo | +0.29 | yes | closest 0.01 mm to the body |
| attached_nose | +0.30 | yes | closest 0.00 mm to the body |
| attached_supports | +0.30 | yes | closest 0.00 mm to the body |
| attached_tethers | +0.30 | yes | closest 0.00 mm to the body |
| block_body_inside_official_block | +0.00 | yes | 0.0 mm3 outside the block |
| block_height | +6.95 | yes | 43.0 mm |
| block_length | +5.87 | yes | 217.1 mm |
| block_width | +0.70 | yes | 64.3 mm |
| team_halo_face_joined | +0.01 | yes | 100.0 % of the halo's rear face has body behind it |
| team_halo_walled | +0.02 | yes | 0.0 % of the 3 mm wall round the halo's seat is air |
| team_rear_supports_at_tips | +0.00 | yes | every support joins the wing at its tips |

## Recommendations

- FIX LEGALITY FIRST: T7.12.1_front_support_in_cylinder, T7.12.1_rear_support_in_cylinder, nose_joint_bond_stress, attached_rwing, T7.13_rear_claw_clearance, P4.load_front_arm_stress, P4.load_front_saddle_stress, P4.load_front_bearing_sag, P4.fit_front_one_piece, P4.machining_front_foam_over_slot, P4.nose_joint_foam_stress, P4.rw_supported.
