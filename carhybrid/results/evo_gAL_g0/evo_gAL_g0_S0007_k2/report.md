# Car report — W 140.0 mm, x_front 55.4 mm, d_halo 18.0 mm

## Mass

| item | value |
|---|---|
| mass as manufactured (T3.6) | 47.43 g |
| mass by the model's rollup | 47.43 g |
| COM x / z | 165.2 / 24.5 mm |
| wheel design | team_stl (mean I 140.8 g·mm²) |

## Legality — 183 checks, 12 failed

| rule | margin | pass | note |
|---|---|---|---|
| P4.fit_front_flush_with_the_underside | -0.02 | **NO** | margin -0.016 |
| P4.load_front_foam_bearing | -0.46 | **NO** | margin -0.455 |
| P4.load_rear_foam_bearing | -0.38 | **NO** | margin -0.379 |
| P4.nose_joint_abs_stress | -17.91 | **NO** | margin -17.906 |
| P4.nose_joint_foam_stress | -37.41 | **NO** | margin -37.406 |
| T3.6_mass | -0.57 | **NO** | 47.43 g incl. 0.00 g ballast (as manufactured) |
| T4.1_single_body | -1.00 | **NO** | 2 bodies |
| T4.7_team_number_room | -1.00 | **NO** | no 8 x 14 mm patch of body between Ref A and the halo |
| T7.3_W_max | -0.00 | **NO** | 140.00 mm |
| nose_joint_bond_stress | -49.05 | **NO** | glued face at x 39.52 mm, 10 mm2: 47.278 MPa normal + 2.273 shear under 2 x (1.0, 0.5, 2.0) N at the wing (foam 0.5 MPa) |
| team_halo_face_joined | -0.12 | **NO** | 87.7 % of the halo's rear face has body behind it; not behind y 0.8-12.2, z 29.8-33.8 |
| team_halo_walled | -0.08 | **NO** | 9.8 % of the 3 mm wall round the halo's seat is air; air at x 55.3-103.8, y 2.8-13.5; % air by height {24.5: 1.0, 25.59: 2.7, 26.68: 25.7} |
| P4.P4.T3.4_rw_width | +1.68 | yes | margin +1.684 |
| P4.P4.T8.2_fw_inside_overhang | +0.30 | yes | margin +0.300 |
| P4.P4.T8.5.2_fw_ahead_of_ref_A | +17.88 | yes | margin +17.883 |
| P4.P4.T8.5.2_fw_height_outboard | +9.37 | yes | margin +9.373 |
| P4.P4.T8.6.1_fw_segment | +2.34 | yes | margin +2.343 |
| P4.P4.T8.6.2_fw_chord_max | +3.18 | yes | margin +3.183 |
| P4.P4.T8.6.2_fw_chord_min | +6.82 | yes | margin +6.817 |
| P4.P4.T8.6.3_fw_thickness_max | +2.73 | yes | margin +2.727 |
| P4.P4.T8.6.3_fw_thickness_min | +1.27 | yes | margin +1.273 |
| P4.P4.T8.7_fw_body | +22.90 | yes | margin +22.896 |
| P4.P4.T8.7_fw_nose | +0.86 | yes | margin +0.864 |
| P4.P4.T8.7_fw_track | +2.35 | yes | margin +2.355 |
| P4.P4.T8.7_fw_wheel | +14.76 | yes | margin +14.759 |
| P4.P4.T9.4.1_rw_behind_ref_B | +4.28 | yes | margin +4.281 |
| P4.P4.T9.4.2_rw_overhang | +6.47 | yes | margin +6.473 |
| P4.P4.T9.4.3_rw_height | +6.89 | yes | margin +6.893 |
| P4.P4.T9.5.1_rw_span | +16.42 | yes | margin +16.419 |
| P4.P4.T9.5.2_rw_chord_max | +3.45 | yes | margin +3.448 |
| P4.P4.T9.5.2_rw_chord_min | +3.78 | yes | margin +3.776 |
| P4.P4.T9.5.3_rw_thick_max | +2.76 | yes | margin +2.763 |
| P4.P4.T9.5.3_rw_thick_min | +0.82 | yes | margin +0.822 |
| P4.P4.T9.5.4_rw_height_deviation | +9.52 | yes | margin +9.519 |
| P4.P4.T9.6_rw_clear_air | +0.20 | yes | margin +0.202 |
| P4.P4.T9.7_rw_seen_from_front | +4.43 | yes | margin +4.425 |
| P4.P4.fw_supported | +0.00 | yes | margin +0.000 |
| P4.P4.rw_T7.9_zones | +1.00 | yes | margin +1.000 |
| P4.P4.rw_support_T7.9_zones | +1.00 | yes | margin +1.000 |
| P4.P4.rw_support_abs_stress | +19.36 | yes | margin +19.360 |
| P4.P4.rw_support_wheel_clear | +17.84 | yes | margin +17.836 |
| P4.P4.rw_supported | +1.00 | yes | margin +1.000 |
| P4.P4.team_rw_no_centre_strut | +10.66 | yes | margin +10.665 |
| P4.T3.7_front_hubcap_clearance | +0.32 | yes | margin +0.323 |
| P4.T3.7_front_support_clearance | +0.32 | yes | margin +0.323 |
| P4.T3.7_nose_clearance | +4.39 | yes | margin +4.387 |
| P4.T3.7_rear_hubcap_clearance | +0.32 | yes | margin +0.323 |
| P4.T3.7_rear_support_clearance | +0.32 | yes | margin +0.323 |
| P4.T3.7_tether_clearance | +0.50 | yes | margin +0.500 |
| P4.T6.1_front_guide | +5.00 | yes | margin +5.000 |
| P4.T6.1_rear_guide | +5.00 | yes | margin +5.000 |
| P4.T6.2_id_max | +1.50 | yes | margin +1.500 |
| P4.T6.2_id_min | +1.00 | yes | margin +1.000 |
| P4.T7.12.1_front_support_in_cylinder | +0.10 | yes | margin +0.100 |
| P4.T7.12.1_rear_support_in_cylinder | +0.84 | yes | margin +0.844 |
| P4.T7.13_front_support_clear_of_claw | +0.62 | yes | margin +0.623 |
| P4.T7.13_rear_support_clear_of_claw | +0.62 | yes | margin +0.623 |
| P4.T7.2_front_gap | +8.50 | yes | margin +8.500 |
| P4.T7.2_rear_gap | +2.50 | yes | margin +2.500 |
| P4.T7.4_front_contact | +0.25 | yes | margin +0.250 |
| P4.T7.4_rear_contact | +0.25 | yes | margin +0.250 |
| P4.T7.5_diameter_max | +3.75 | yes | margin +3.753 |
| P4.T7.5_diameter_min | +0.25 | yes | margin +0.247 |
| P4.T8.2_nose_cone_overhang | +8.33 | yes | margin +8.331 |
| P4.T8.5.1_nose_half_width | +0.20 | yes | margin +0.200 |
| P4.T8.5.1_nose_height | +0.20 | yes | margin +0.200 |
| P4.fit_front_arm_reaches_disc | +18.43 | yes | margin +18.432 |
| P4.fit_front_clear_of_chamber_wall | +0.00 | yes | margin +0.000 |
| P4.fit_front_closed_solid | +0.00 | yes | margin +0.000 |
| P4.fit_front_disc_in_rim | +1.22 | yes | margin +1.220 |
| P4.fit_front_hubcap_in_rim | +1.22 | yes | margin +1.220 |
| P4.fit_front_one_piece | +0.00 | yes | margin +0.000 |
| P4.fit_rear_arm_reaches_disc | +11.82 | yes | margin +11.821 |
| P4.fit_rear_clear_of_chamber_wall | +0.00 | yes | margin +0.000 |
| P4.fit_rear_closed_solid | +0.00 | yes | margin +0.000 |
| P4.fit_rear_disc_in_rim | +1.22 | yes | margin +1.220 |
| P4.fit_rear_flush_with_the_underside | +0.05 | yes | margin +0.047 |
| P4.fit_rear_hubcap_in_rim | +1.22 | yes | margin +1.220 |
| P4.fit_rear_one_piece | +0.00 | yes | margin +0.000 |
| P4.load_front_arm_stress | +17.04 | yes | margin +17.043 |
| P4.load_front_bearing_sag | +0.01 | yes | margin +0.013 |
| P4.load_front_disc_stress | +14.24 | yes | margin +14.243 |
| P4.load_front_saddle_stress | +19.37 | yes | margin +19.369 |
| P4.load_front_stub_stress | +12.20 | yes | margin +12.200 |
| P4.load_rear_arm_stress | +16.89 | yes | margin +16.889 |
| P4.load_rear_bearing_sag | +0.01 | yes | margin +0.010 |
| P4.load_rear_disc_stress | +6.22 | yes | margin +6.222 |
| P4.load_rear_saddle_stress | +17.44 | yes | margin +17.441 |
| P4.load_rear_stub_stress | +12.22 | yes | margin +12.222 |
| P4.machining_front_foam_over_slot | +0.00 | yes | margin +0.001 |
| P4.machining_front_slot_cut_from_below | +0.19 | yes | margin +0.194 |
| P4.machining_rear_foam_over_slot | +0.00 | yes | margin +0.000 |
| P4.machining_rear_slot_cut_from_below | +0.20 | yes | margin +0.200 |
| T3.3_only_listed_parts | +0.00 | yes | listed parts only |
| T3.4_width_max | +1.80 | yes | 83.2 mm |
| T3.4_width_min | +18.20 | yes | 83.2 mm |
| T3.5_height | +6.89 | yes | 58.1 mm |
| T3.7_clearance | +0.32 | yes | lowest non-wheel part: supports at 1.82 mm |
| T4.2_cargo_between_axles | +40.00 | yes | 40.0 mm behind the front axle, 40.0 mm ahead of the rear |
| T4.2_cargo_inside_body | +0.00 | yes | 0.3 mm3 missing |
| T4.4.1_halo_unchanged | +0.10 | yes | length, width, height [50.0, 25.0, 15.19] mm (y 0.00 to 12.50); official [50.0, 25.0, 15.19] mm (file y -12.50 to 0.00) |
| T4.4.2_halo_seen_from_front | +0.00 | yes | clear |
| T4.4.2_halo_seen_from_side | +0.00 | yes | clear |
| T4.4.3_halo_seen_from_top | +0.00 | yes | clear |
| T4.4.4_halo_fits_pocket | +0.00 | yes | 2.2 mm3 of one half of the halo in the foam |
| T4.4.4_pocket_floor | +0.13 | yes | within 0.375 mm of 24.0 mm; tops [24.37, 23.9, 23.9, 24.37, 24.22, 24.2, 24.2, 24.22] at x 65.4/105.4, pocket x 57.4-107.4 |
| T4.6_logo_decal_room | +0.00 | yes | 30 x 15 mm decal fits on the side |
| T5.1_diameter_max | +0.32 | yes | 18.5 plug: widest 18.180 mm fits; widest across 18.51 mm |
| T5.1_diameter_min | +0.17 | yes | 18.0 plug: the bore takes 18.175 mm all through |
| T5.2_height_max | +8.83 | yes | centre 31.17 mm above the track |
| T5.2_height_min | +1.17 | yes | centre 31.17 mm above the track |
| T5.3_depth_max | +8.57 | yes | 49.43 mm deep |
| T5.3_depth_min | +4.43 | yes | 49.43 mm deep |
| T5.4_angle | +2.96 | yes | -0.04 deg to the track |
| T5.5_chamber_clear | +0.00 | yes | nothing in the chamber |
| T5.5_wall | +0.00 | yes | 100.0% of the 3 mm annulus is solid |
| T5.6_cartridge_seen_all_round | +0.00 | yes | nothing round the cartridge |
| T5.6_protrusion | +10.07 | yes | shortest cartridge sticks out 15.07 mm |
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
| T7.12.1_front_support_in_cylinder | +0.10 | yes | reaches 14.02 mm from the axle, wheel radius 14.12 mm |
| T7.12.1_rear_support_in_cylinder | +0.84 | yes | reaches 13.28 mm from the axle, wheel radius 14.12 mm |
| T7.13_front_claw_clearance | +0.00 | yes | 0 of 552 claw points blocked |
| T7.13_rear_claw_clearance | +0.00 | yes | 0 of 552 claw points blocked |
| T7.1_four_wheels | +0.00 | yes | a front and a rear wheel each side |
| T7.2_front_gap | +8.50 | yes | 46.50 mm between the wheels |
| T7.2_rear_gap | +2.50 | yes | 32.50 mm between the wheels |
| T7.3_W_min | +20.00 | yes | 140.00 mm |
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
| T8.2_nose_overhang | +0.30 | yes | 39.7 mm ahead of Ref A (fwing) |
| T8.5.1_nose_half_width | +0.50 | yes | 14.50 mm out |
| T8.5.1_nose_z | +0.50 | yes | 24.50 mm high |
| T8.5.2_front_wing_ahead_of_ref_A | +17.88 | yes | reaches -17.88 mm past Ref A |
| T8.5.2_front_wing_height_outboard | +9.37 | yes | 10.63 mm high beyond 15 mm out |
| T8.6.1_front_span | +2.77 | yes | two segments of 27.77 mm (centre break to y 13.78) |
| T8.6.2_front_chord_max | +3.18 | yes | longest 21.82 mm |
| T8.6.2_front_chord_min | +6.82 | yes | shortest 21.82 mm |
| T8.6.2_front_vanes_overlap | +0.00 | yes | 1 element(s); one element |
| T8.6.3_front_thickness_max | +2.73 | yes | thickest 3.27 mm |
| T8.6.3_front_thickness_min | +1.27 | yes | thinnest 3.27 mm |
| T8.7_front_wing_clear_air_all_parts | +0.65 | yes | 5.65 mm to nose |
| T8.8_front_wing_seen_from_front | +0.00 | yes | 0.0 % of the wing outside the nose is hidden |
| T9.4.1_rear_wing_behind_ref_B | +4.28 | yes | starts +4.28 mm behind Ref B |
| T9.4.2_rear_overhang | +6.47 | yes | rear wing and support end 33.53 mm behind Ref B |
| T9.5.1_rear_span | +17.20 | yes | 67.20 mm unbroken (its own supports do not break it; other parts break it at y []) |
| T9.5.2_rear_chord_max | +3.45 | yes | longest 21.55 mm |
| T9.5.2_rear_chord_min | +3.79 | yes | shortest 18.79 mm |
| T9.5.2_rear_vanes_overlap | +0.00 | yes | 1 element(s); one element |
| T9.5.3_rear_thickness_max | +2.76 | yes | thickest 3.24 mm |
| T9.5.3_rear_thickness_min | +0.82 | yes | thinnest 2.82 mm |
| T9.5.4_rear_height_deviation | +9.53 | yes | top surface varies 5.47 mm |
| T9.6_rear_wing_clear_air_all_parts | +0.51 | yes | 5.51 mm to rwing_support_0 |
| T9.7_rear_wing_seen_from_front | +0.00 | yes | 0.0 % of the rear wing is hidden |
| attached_fwing | +0.29 | yes | closest 0.01 mm to the body |
| attached_halo | +0.30 | yes | closest 0.00 mm to the body |
| attached_nose | +0.30 | yes | closest 0.00 mm to the body |
| attached_rwing | +0.30 | yes | closest 0.00 mm to the body |
| attached_supports | +0.30 | yes | closest 0.00 mm to the body |
| attached_tethers | +0.30 | yes | closest 0.00 mm to the body |
| block_body_inside_official_block | +0.00 | yes | 0.0 mm3 outside the block |
| block_height | +8.08 | yes | 41.9 mm |
| block_length | +2.35 | yes | 220.7 mm |
| block_width | +6.24 | yes | 58.8 mm |
| team_rear_supports_at_tips | +0.00 | yes | every support joins the wing at its tips |

## Recommendations

- FIX LEGALITY FIRST: T7.3_W_max, nose_joint_bond_stress, T4.1_single_body, T3.6_mass, team_halo_face_joined, team_halo_walled, T4.7_team_number_room, P4.load_front_foam_bearing, P4.fit_front_flush_with_the_underside, P4.load_rear_foam_bearing, P4.nose_joint_foam_stress, P4.nose_joint_abs_stress.
