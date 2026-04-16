output "instance_public_ip" {
  description = "Public IP address of the EC2 migration instance"
  value       = aws_instance.migration.public_ip
}

output "ssh_command" {
  description = "SSH command to connect to the EC2 instance"
  value       = "ssh -i key/ec2-rclone.pem ec2-user@${aws_instance.migration.public_ip}"
}
