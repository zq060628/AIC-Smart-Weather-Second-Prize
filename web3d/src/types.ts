export type DataMode = 'DEMO_SYNTHETIC' | 'REAL_HISTORICAL' | 'LIVE_FORECAST'
export type RouteMethod = 'direct' | 'shortest' | 'weather' | 'robust' | 'budget'
export type RouteSelection = RouteMethod | 'replanned'
export type CameraMode = 'overview' | 'follow' | 'free'
export type RiskLayer = 'risk' | 'uncertainty' | 'wind_speed' | 'scenario' | 'rain_probability'
export interface WeatherFrame {hour:number;valid_time:string}
export interface WeatherTimeline {mode:DataMode;timezone:string;step_hours:number;source:string;refresh_interval_seconds:number|null;frames:WeatherFrame[];examples?:{hour:number;label:string}[]}
export interface MissionConfig {
  decision_time?:string
  precipitation_model:'hurdle'|'additive'
  scenario_model:'conditional'|'trajectory';observation_assist:boolean
  budget_enabled:boolean;risk_budget:number;scenario_samples:128|256|512;time_aware:boolean;max_duration_minutes:number;max_energy_wh:number;max_turn_deg:45|90|135|180
  mode: DataMode; altitude_m: number; hour: number; uav_profile: 'demo_quad' | 'demo_inspection' | 'mavic3e_inspection'
  optimized: boolean; spatial_weather:boolean; risk_weight: number; uncertainty_weight: number
  start: {row:number;col:number}; goal: {row:number;col:number}
}
export interface Candidate {
  scenario_exceedance?:number;budget?:number
  hour:number; altitude_m:number; feasible:boolean; score:number|null; valid_time?:string; information_time?:string
  expected_risk?:number; uncertainty?:number; distance_m?:number; duration_s?:number; energy_wh?:number; reason?:string
}
export interface OptimizationResult {
  spatial_weather?:boolean
  best:Candidate|null; candidates:Candidate[]; candidate_count:number; feasible_count:number
  decision_time:string; objective:string; availability_basis:string
}
export interface OptimizationPreferences {horizon_hours:number;altitudes_m:number[];delay_penalty:number;uncertainty_weight:number}
export interface ReplanResult {triggered:boolean;route:RouteData;risk_field:RiskField;event_label:string;current_index:number}
export interface Coordinate {latitude:number;longitude:number;altitude_m:number;row:number;col:number;arrival_s?:number}
export interface BudgetReport {budget:number;scenario_exceedance?:number;failed_scenarios?:number;samples?:number;meets_budget:boolean;nominal_thresholds_passed?:boolean;remaining_budget?:number;factor_exceedance?:Record<string,number>;time_aware?:boolean;turn_count?:number;reason?:string;search_truncated?:boolean}
export interface StableDecision {action:'keep'|'local'|'global'|'no_feasible';reason:string;previous_exceedance:number;selected_exceedance:number|null;previous_duration_s:number;selected_duration_s:number|null;switch_cost_s:number;minimum_gain_s:number;current_node:number[]}
export interface StableUpdateResult {mission_id:string;route:RouteData|null;risk_field:RiskField;metadata:Metadata;decision:StableDecision;history:StableDecision[]}
export interface RouteData {
  budget_report?:BudgetReport|null
  decision?: {status:string;operational_clearance:boolean;physical_thresholds_passed:boolean;violations:string[];reasons:string[]}
  route_id:string;method:RouteMethod;nodes:number[][];coordinates:Coordinate[];path_hash:string
  distance_m:number;duration_s:number;energy_wh:number;point_risk:number;max_risk:number
  expected_risk:number;risk_std:number;risk_interval:number[];risk_score_exceedance_frequency:number
  uncertainty_exposure:number;feasible:boolean;failure_reason:string
}
export interface Metadata {
  precipitation_model?:string
  observation?:{value:number;observed_at:string;age_minutes:number;station:string}|null;scenario_model?:string;profile_name?:string;profile_source?:string;usable_energy_wh?:number|null;mission_duration_limit_s?:number|null
  spatial_weather?:boolean;spatial_model_version?:string;spatial_model_label?:string;spatial_model_basis?:string
  data_mode:DataMode;mode_label:string;forecast_source:string;forecast_valid_time:string|null
  forecast_information_time:string|null;forecast_issue_time_status:string;lead_time_hours:number|null
  model_version:string;dataset_version:string;risk_model_version:string;residual_calibration_version:string
  altitude_m:number;mission_label:string;decision_constraint:string
  sample_point_count?:number;provider_grid_point_count?:number;retrieved_at?:string;refresh_interval_seconds?:number
}
export interface MissionResult {
  request?:MissionConfig;mission_id:string;metadata:Metadata;start:number[];goal:number[]
  routes:Partial<Record<RouteMethod,RouteData>>;failures:Record<string,string>
  route_divergence:{shortest_vs_weather_pct:number|null;shortest_vs_robust_pct:number|null}
}
export interface RiskCell {
  rain_probability?:number
  scenario_exceedance?:number
  row:number;col:number;latitude:number;longitude:number;risk:number;point_risk:number
  uncertainty:number;exceedance_frequency:number;wind_speed:number;wind_direction:number
  gust:number;rain:number;visibility:number;blocked:boolean
}
export interface RiskField {rows:number;cols:number;cell_size_m:number;heading_deg:number;cells:RiskCell[];risk_budget?:number;evaluation_time?:string|null;rain_window_start?:string;rain_window_end?:string;risk_basis?:'joint_scenarios'|'snapshot_residuals';risk_samples?:number}
export interface SegmentExplanation {
  rain_probability?:number|null
  arrival_s?:number;scenario_exceedance?:number
  index:number;heading_deg:number;expected_risk:number;crosswind_mps:number;gust_mps:number;dominant_factor:string
  contributions:Record<string,number>;wind_speed_mps:number;wind_direction_deg:number;rain_mm_h:number;visibility_m:number;uncertainty:number
}
export interface Explanation {
  expected_risk:number;contributions:Record<string,number>;shares:Record<string,number>;segments:SegmentExplanation[]
  comparison_to_shortest:null|{route_changed:boolean;risk_reduction:number;distance_increase_pct:number;display_message:string}
  highest_risk_segment:null|SegmentExplanation
}
