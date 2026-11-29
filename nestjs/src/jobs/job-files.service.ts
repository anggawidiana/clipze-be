import { Injectable, NotFoundException, OnModuleInit } from '@nestjs/common';
import { copyFile, mkdir, rename, rm, stat, unlink } from 'node:fs/promises';
import { basename, extname, join } from 'node:path';
import { env } from '../config/env.js';
import { JOB_ID_PATTERN } from './job-file.constants.js';

@Injectable()
export class JobFilesService implements OnModuleInit {
  async onModuleInit(): Promise<void> {
    await mkdir(this.jobsDir, { recursive: true });
    await mkdir(this.tempDir, { recursive: true });
  }

  get dataDir(): string {
    return env.dataDir;
  }

  get jobsDir(): string {
    return join(this.dataDir, 'jobs');
  }

  get tempDir(): string {
    return join(this.dataDir, 'tmp');
  }

  jobDir(jobId: string): string {
    if (!JOB_ID_PATTERN.test(jobId)) {
      throw new Error(`Job ID tidak valid: ${jobId}`);
    }

    return join(this.jobsDir, jobId);
  }

  async createJobDir(jobId: string): Promise<string> {
    const directory = this.jobDir(jobId);
    await mkdir(directory, { recursive: true });
    return directory;
  }

  async removeJobDir(jobId: string): Promise<void> {
    await rm(this.jobDir(jobId), { recursive: true, force: true });
  }

  async moveUploadedFile(
    file: Express.Multer.File,
    jobId: string,
  ): Promise<string> {
    const fileName = `source${extname(file.originalname).toLowerCase()}`;
    const targetPath = join(this.jobDir(jobId), fileName);

    try {
      await rename(file.path, targetPath);
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== 'EXDEV') {
        throw error;
      }

      await copyFile(file.path, targetPath);
      await unlink(file.path).catch(() => undefined);
    }

    return fileName;
  }

  async removeTempFile(filePath: string): Promise<void> {
    await unlink(filePath).catch(() => undefined);
  }

  /**
   * Resolves a file stored inside a Job directory. The stored name must be a
   * plain file name so a caller can never escape the Job directory.
   */
  resolveJobFile(jobId: string, relativePath: string): string {
    const fileName = basename(relativePath);

    if (!relativePath || fileName !== relativePath) {
      throw new Error('Nama file tidak valid.');
    }

    return join(this.jobDir(jobId), fileName);
  }

  async assertFileExists(filePath: string, message: string): Promise<number> {
    try {
      const info = await stat(filePath);
      return info.size;
    } catch {
      throw new NotFoundException({ code: 'FILE_NOT_FOUND', message });
    }
  }
}
