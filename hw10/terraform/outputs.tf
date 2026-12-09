output "sql_instance_connection_name" {
  description = "Cloud SQL connection name, for the Python connector library (INSTANCE_CONNECTION_NAME)."
  value       = google_sql_database_instance.main.connection_name
}

output "load_balancer_ip" {
  description = "Reserved static IP that will front the load balancer."
  value       = google_compute_address.lb_ip.address
}

# Rest populated as each resource file is added.
