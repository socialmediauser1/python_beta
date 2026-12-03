output "app_url" {
  description = "Public URL of the service."
  value       = "http://${aws_lb.app.dns_name}"
}

output "asg_name" {
  description = "Auto Scaling group, for failover and instance-refresh commands."
  value       = aws_autoscaling_group.app.name
}

output "target_group_arn" {
  description = "Use with `aws elbv2 describe-target-health`."
  value       = aws_lb_target_group.app.arn
}

output "db_private_ip" {
  description = "Private address of the PostgreSQL instance."
  value       = aws_instance.db.private_ip
}

output "availability_zones" {
  description = "AZs the app is spread over."
  value       = local.azs
}

output "admin_username" {
  description = "Administrator created on first start."
  value       = var.admin_username
}

output "admin_password" {
  description = "Generated administrator password: terraform output -raw admin_password"
  value       = random_password.admin.result
  sensitive   = true
}
